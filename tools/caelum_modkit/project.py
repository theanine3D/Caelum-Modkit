"""Content-addressed stock, explicit saves/history and texture/card modpacks."""
from __future__ import annotations
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import zipfile

from .catalog import atomic_json, resolve
from decimal import Decimal
from .disc import Disc
from .formats import FormatError, ascii_fold, prs_decode
from .textures import import_png
from . import adx, dice_text, music_catalog, musyx, shop_text, text_archive, palettes
from . import gsl as gsl_archive
from .ai_parameters import is_asset as is_ai_asset
from .particle_tables import is_asset as particle_is_asset
from . import battle_maps as maps


def sha(data):
    return hashlib.sha256(data).hexdigest()


def atomic_bytes(path, data):
    import tempfile
    path = Path(path)
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


# The project's catalog (the disc index it was made with: asset ids are the keys of every edit) is stored gzip-compressed
# since 0.8.5 as catalog-<16 hex of its JSON's SHA-256>.json.gz (31 MB of indented JSON -> about 2.6 MB on a PAL
# disc). catalog_sha256 in the manifest is always the SHA-256 of the uncompressed JSON, so an older project's plain
# catalog(-<hex>).json has the same digest; it is compressed when the project is opened (Project._compress_catalog).
CATALOG_NAME = re.compile(r"catalog(-[0-9a-f]{16})?\.json(\.gz)?")
CATALOG_LIMIT = 128 << 20


def catalog_text(report):
    """The catalog's JSON bytes (the form its digest is taken of)."""
    return (json.dumps(report, indent=2, ensure_ascii=True) + chr(10)).encode("utf-8")


def catalog_gzip(text):
    """Compressed catalog bytes; deterministic (no time stamp, no file name), so the same catalog gives the same file."""
    import gzip
    return gzip.compress(text, compresslevel=6, mtime=0)


def read_catalog(path):
    """The uncompressed JSON bytes of a project catalog file (.json or .json.gz), within CATALOG_LIMIT."""
    path = Path(path)
    if path.stat().st_size > CATALOG_LIMIT:
        raise FormatError("Project catalog exceeds size limits")
    raw = path.read_bytes()
    if path.name.endswith(".gz"):
        import zlib
        stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            raw = stream.decompress(raw, CATALOG_LIMIT + 1)
        except zlib.error as error:
            raise FormatError(f"Project catalog is damaged: {error}") from None
        if len(raw) > CATALOG_LIMIT or stream.unconsumed_tail:
            raise FormatError("Project catalog exceeds size limits")
        if not stream.eof:
            raise FormatError("Project catalog is damaged: the compressed file is cut short")
    return raw


def write_catalog_file(root, text):
    """Write a catalog's compressed file into a project folder; returns (file name, digest of the JSON)."""
    digest = sha(text);name = f"catalog-{digest[:16]}.json.gz"
    atomic_bytes(Path(root) / name, catalog_gzip(text))
    return name, digest


def replace_file(finished, target):
    """Give a finished file (written beside target) the target's name in one step, replacing an existing file of that
    name. Windows refuses while another program has the old file open: then nothing changes and the error says why."""
    try:
        os.replace(finished, target)
    except PermissionError:
        raise FormatError(f"{Path(target).name} is open in another program (Caelum, a ZIP viewer, an upload); "
                          "close it there, or choose another file name, and build again") from None


# Files a project may add (chapter_creator): story chapter files, under Scenario/, ASCII names.
# Added chapter files (chapter_creator) and added music streams at the disc root (music_catalog.add_track: the runtime
# finds pack files by file name before the disc's, so a new stream name plays wherever the game asks for it).
# New scenes (new_scenes.py) add the scene files of the two free battle-stage names the game's area list names
# (stage 10 "MapMan", stage 16 "n_map_13"): copies of a stock stage's files whose stock is that template file.
# New lobbies (new_lobbies.py) add a card lobby's scene files under map_cardlobby06.. (lobby numbers 20..63) and the
# packed list caelum_lobbies.txt.
# City scenes (new_cities.py) add a stock city's scene files under map_city03.. and the packed list caelum_cities.txt.
# The music list (music_list.py: Edit Jukebox, New Music) is the packed caelum_music.txt.
# The COM deck list (com_decks.py: Battles tab, Edit COM Decks) is the packed caelum_com_decks.txt.
# Story Character weapons (sc_weapons.py: Cards tab, Story Character Weapons) are the packed caelum_sc_weapons.txt.
NEW_FILE_NAME = re.compile(r"Scenario/snr_(hero|dark)_\d{2,3}/[A-Za-z0-9_]{1,48}\.(bin|dat)|[A-Za-z0-9_]{1,40}\.adx|caelum_new_(cards|scenes)\.json|caelum_scene_culling\.json|caelum_story_chars\.json"
                           r"|Scene/(MapMan|n_map_13)(?i:n\.rel|c\.rel|\.gvm|\.tam|i\.bin|s\.gj|s\.nj|s\.gvm|s\.njm)"
                           r"|(MapMan|n_map_13)(?i:d\.dat)|SET/(MapMan|n_map_13)(?i:o\.dat)"
                           r"|caelum_lobbies\.txt|Scene/map_cardlobby(0[6-9]|[1-4]\d)(?i:n\.rel|c\.rel|\.gvm|\.tam|s\.gj|s\.gvm|s\.njm)"
                           r"|SET/map_cardlobby(0[6-9]|[1-4]\d)o\.dat|map_city(0[3-9]|[1-9]\d)d\.dat"
                           r"|caelum_music\.txt|caelum_com_decks\.txt|caelum_game_rules\.txt|caelum_sc_weapons\.txt|caelum_lobby_lights\.bin|caelum_cities\.txt|Scene/map_city(0[3-9]|[1-9]\d)(?i:\.gvm|_00n\.rel|_00c\.rel|_00\.tam|_00i\.bin|_00s\.gj|_00s\.gvm|_00s\.njm)"
                           r"|DownloadQuests/m\d{6}p_[efgjs]\.bin|caelum_imported_pack\.json"
                           r"|[A-Za-z0-9_]{1,43}\.bml")   # a custom character (new_characters.py): a copy of a disc BML
SCENE_FILE_KINDS = ("Scene render/set REL", "Scene collision REL", "GVM texture bank", "Texture animation", "Ninja model",
                    "Ninja motion", "Data (schema unresolved)")
NEW_FILE_KINDS = ("Story chapter descriptor", "Quest bytecode", "NPC placement set", "Object placement set", "ADX stream", "New cards",
                  "New scenes", "New lobbies", "New cities", "Music list", "COM decks", "Game rules", "Story Character weapons", "Lobby lighting", "Download quest", "Scene culling settings", "Imported modpack content", "Story characters", "BML archive") + SCENE_FILE_KINDS

PACK_REGIONS = ("", "any", "pal", "usa", "japan")   # mod.txt region (Caelum modpacks.cpp); "" = the source disc's


def region_specific(path):
    """True when a disc file differs between the PAL, USA and Japan discs or is missing from one (region_files.json,
    from the three revision-0 discs): a pack that changes it must target its source region. Scenes, AI parameters and
    most models, textures and audio are byte-identical on all three discs."""
    global _REGION_FILES
    if _REGION_FILES is None:
        table = json.loads((Path(__file__).with_name("region_files.json")).read_text(encoding="utf-8"))
        _REGION_FILES = set(table["differ"]) | set(table["not_on_every_disc"])
    return path.replace(chr(92), "/").lower() in _REGION_FILES


_REGION_FILES = None

# Caelum's online rule (caelum/runtime/pso_mod_api.h, pso_mod_cosmetic_file; check_modkit_auto_preview keeps the two
# in step): online, an offline-installed pack keeps only files that change looks or sound.
ONLINE_EXTENSIONS = (".gvm", ".gvr", ".pvm", ".bml", ".nj", ".gj", ".njm", ".pae", ".tam", ".adx", ".acx", ".samp", ".sdir",
                     ".proj", ".pool", ".sfd", ".afs", ".png", ".bmp")


def online_cosmetic(entry):
    """True when Caelum keeps this pack entry active online (textures, scenes, models, motions, 2D, audio, particle
    effect tables); the same rule as pso_mod_cosmetic_file in caelum/runtime/pso_mod_api.h."""
    low = entry.replace(chr(92), "/").lower();base = low.rsplit("/", 1)[-1]
    if low.startswith(("texturepack/", "scene/")) or base in ("plymotiondata.rlc", "plymotionnpctown.cpt"):
        return True
    if base.startswith(('map_', 'n_map_', 'r_map_', 'mapman')) and base.endswith(('n.rel', 'c.rel', 't.rel')):
        return True
    if base.startswith("npc_") and base.endswith("_data.rel") and len(base) > 13:
        return True
    if base.startswith("particleentry") and base.endswith(".dat"):   # particle effect tables: looks only
        return True
    if base == "caelum_lobby_lights.bin":   # a lobby's own light and fog (scene_lighting): looks only
        return True
    return "." in base and base[base.rindex("."):] in ONLINE_EXTENSIONS


class Project:
    def __init__(self, directory):
        self.root = Path(directory).resolve()
        self.path = self.root / "project.caelum-modkit.json"
        if self.path.stat().st_size > 16 << 20:
            raise FormatError("Project manifest exceeds size limits")
        self.state = json.loads(self.path.read_text(encoding="utf-8"))
        if self.state.get("schema") != 1:
            raise FormatError("Unsupported project schema")
        name = self.state.get("catalog_file", "catalog.json")
        if not isinstance(name, str) or not CATALOG_NAME.fullmatch(name):
            raise FormatError("Invalid project catalog file name")
        self.catalog_path = self.root / name
        text = read_catalog(self.catalog_path)
        if sha(text) != self.state["catalog_sha256"]:
            raise FormatError("Project catalog checksum mismatch")
        self.report = json.loads(text.decode("utf-8"))
        self.report["source"] = self.state["source"]
        self.attach_new_files()
        from .quest_sets import refresh_catalog
        refresh_catalog(self.report)
        if not 0 <= self.state["cursor"] < len(self.state["history"]):
            raise FormatError("Invalid history cursor")
        if len(self.state["history"]) > 10000:
            raise FormatError("Project history exceeds 10,000 checkpoints")
        for digest in self.state["stock"].values():
            self.object(digest)
        for history in self.state["history"]:
            for key, digest in history.items():
                self.editable_asset(int(key))
                self.object(digest)
        self.saved = copy.deepcopy(self.state)
        if not name.endswith(".gz"):
            self._compress_catalog(text)
        if Path(self.report["source"]).is_file():
            from .quest_sets import repair_scene_sets
            repair_scene_sets(self)

    @classmethod
    def create(cls, directory, report, name="My Mod", author="Mod Author", version="1.0"):
        root = Path(directory).resolve()
        if root.exists():
            raise FormatError("Choose a NEW project directory")
        if not report.get("complete"):
            raise FormatError("A complete inventory is required")
        cls.metadata(name, author, version, report["identity"]["region"])
        root.mkdir(parents=True)
        (root / "objects").mkdir()
        catalog_file, digest = write_catalog_file(root, catalog_text(report))
        state = {"schema": 1, "source": report["source"], "catalog_file": catalog_file, "catalog_sha256": digest,
                 "metadata": {"name": name, "author": author, "version": version, "region": report["identity"]["region"]},
                 "stock": {}, "history": [{}], "cursor": 0}
        atomic_json(root / "project.caelum-modkit.json", state)
        return cls(root)

    # Modpack versions are plain numbers (2026-11-20, user): digits with at most one decimal point, so Auto-increment
    # version can add 0.1. Letters ("1.0a") are refused.
    VERSION_PATTERN = re.compile(r"[0-9]{1,9}(\.[0-9]{1,9})?")

    @staticmethod
    def next_version(version):
        """Pack Settings > Auto-increment version: version + 0.1, keeping its decimal places (at least one):
        1.0 -> 1.1, 1.9 -> 2.0, 2 -> 2.1, 1.25 -> 1.35."""
        if not Project.VERSION_PATTERN.fullmatch(version.strip()):
            raise FormatError("Version must be a number such as 1.0 or 2.15 (digits and one decimal point, no letters)")
        places = max(1, len(version.strip().partition(".")[2]))
        return f"{Decimal(version.strip()) + Decimal('0.1'):.{places}f}"

    @staticmethod
    def metadata(name, author, version, region, website="", pack_region="", server_keys="", auto_version=False):
        """Checks the pack settings. website and pack_region are optional (blank): mod.txt's website line and its region
        (blank = the source disc's region; "any" loads the pack whatever the player's disc region is). server_keys
        (blank = an ordinary pack): the public keys of the servers a server modpack is made for (server_pack.py)."""
        from .server_pack import ServerPackError, parse_server_keys
        try:
            parse_server_keys(server_keys)
        except ServerPackError as error:
            raise FormatError(str(error))
        if region not in ("pal", "usa", "japan"):
            raise FormatError("A supported regional source is required")
        for value in (name, author, version):
            if not value.strip() or len(value.encode("utf-8")) > 256 or any(ord(c) < 32 for c in value):
                raise FormatError("Name, author and version must be nonempty single lines, at most 256 UTF-8 bytes")
        if not Project.VERSION_PATTERN.fullmatch(version.strip()):
            raise FormatError("Version must be a number such as 1.0 or 2.15 (digits and one decimal point, no letters)")
        if len(website.encode("utf-8")) > 512 or any(ord(c) < 32 for c in website):
            raise FormatError("Website must be a single line of at most 512 UTF-8 bytes (or blank)")
        if pack_region not in PACK_REGIONS:
            raise FormatError("Region must be blank, any, pal, usa or japan")

    @property
    def dirty(self):
        return self.state != self.saved

    @property
    def edits(self):
        return self.state["history"][self.state["cursor"]]

    def object(self, digest):
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise FormatError("Invalid project object hash")
        path = self.root / "objects" / digest
        if path.stat().st_size > 256 << 20:
            raise FormatError("Project file is too large (maximum 256 MiB).")
        data = path.read_bytes()
        if sha(data) != digest:
            raise FormatError("Project stock/edit object checksum mismatch")
        return data

    def store(self, data):
        digest = sha(data)
        path = self.root / "objects" / digest
        try:
            with path.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            self.object(digest)
        return digest

    def save(self):
        self.state["source"] = self.report["source"]
        atomic_json(self.path, self.state)
        self.saved = copy.deepcopy(self.state)

    SAVE_AS_SKIP = ("test-runs",)   # Test in Caelum runs (built modpacks, card copies) stay with the old folder

    def save_as(self, directory):
        """Copy the whole project to a new folder (objects, catalog, manifest; not test-runs) and save the current state
        there, unsaved edits and the Undo / Redo history included. Returns the Project of the new folder, which callers
        use from then on; the old folder keeps its last saved state."""
        import shutil
        target = Path(directory).resolve()
        if target == self.root or target.is_relative_to(self.root) or self.root.is_relative_to(target):
            raise FormatError("Choose a folder outside the current project folder")
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise FormatError("Choose a new or empty folder for the project")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copytree(self.root, target, ignore=shutil.ignore_patterns(*self.SAVE_AS_SKIP), dirs_exist_ok=True)
            state = copy.deepcopy(self.state)
            state["source"] = self.report["source"]
            atomic_json(target / self.path.name, state)
            moved = Project(target)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        moved.report = self.report   # the catalog the Modkit has open (a newer scan of the same disc may have been adopted)
        return moved


    CATALOG_IDENTITY = ("disc_id", "revision", "fst_sha256", "header_sha256")

    @property
    def game(self):
        """'ep3' or 'ep12': the game of the disc this project was made from (its catalog's identity, game_profiles).
        Episode III and Episode I&II disc IDs differ (GPS / GPO), so the identity checks below already keep a project
        to its own game's disc."""
        from . import game_profiles
        return game_profiles.game(self.report)

    def refresh_catalog(self, report):
        """Adopt a newer scan of the same disc (e.g. after a Modkit update reclassified files). Asset numbering,
        names, contents and locations must be identical, because edits are stored by asset number; only the
        descriptions (kind, category, evidence) may differ. Returns True when anything changed. The refreshed
        catalog is written with the next save."""
        if not report.get("complete") or any(report["identity"].get(k) != self.report["identity"].get(k) for k in self.CATALOG_IDENTITY):
            raise FormatError("This scan is of a different disc than the project's")
        old, new = self.report["assets"][:self.disc_count], report["assets"][:report["assets_count"]]
        def key(a):
            return (a["id"], a["name"], a.get("sha256"), a["size"], a["parent"], a["depth"], json.dumps(a["locator"], sort_keys=True))
        if len(old) != len(new) or any(key(a) != key(b) for a, b in zip(old, new)):
            raise FormatError("The disc index lists different files than this project's catalog; the project keeps its own catalog")
        volatile = ("source", "tool_version", "capabilities", "index_cache", "elapsed_seconds", "assets")
        same = ({k: v for k, v in self.report.items() if k not in volatile} == {k: v for k, v in report.items() if k not in volatile}
                and self.report["assets"][:self.disc_count] == report["assets"][:report["assets_count"]])
        report["source"] = self.report["source"] if not Path(report.get("source", "")).is_file() else report["source"]
        same = same and len(report["assets"]) == report["assets_count"]
        self.report = report
        self.attach_new_files()
        if not same:
            self.write_catalog()
        return not same

    def write_catalog(self):
        """Store the current catalog under a new name, then switch the manifest to it in one atomic write (the
        last saved state, so unsaved edits stay unsaved); an interruption leaves the previous pair valid."""
        disc = dict(self.report, assets=self.report["assets"][:self.disc_count])   # the project's added files stay in the manifest
        name, digest = write_catalog_file(self.root, catalog_text(disc))
        self._switch_catalog(name, digest)

    def _compress_catalog(self, text):
        """An older project's plain catalog: store the same JSON compressed and switch the saved manifest to it (the
        digest is unchanged). A folder that cannot be written keeps the plain file; the project opens either way."""
        try:
            name, digest = write_catalog_file(self.root, text)
            self._switch_catalog(name, digest)
        except OSError:
            pass

    def _switch_catalog(self, name, digest):
        saved = copy.deepcopy(self.saved);saved["catalog_file"], saved["catalog_sha256"] = name, digest
        atomic_json(self.path, saved)
        self.saved = saved;self.state["catalog_file"], self.state["catalog_sha256"] = name, digest
        old, self.catalog_path = self.catalog_path, self.root / name
        if old != self.catalog_path:
            try:old.unlink()
            except OSError:pass

    # ---- files the project adds (new story chapters, chapter_creator) ----
    # Each is a catalog entry after the disc's (id = disc asset count + n), listed in the manifest's "new_files" and
    # never removed. Its original content is empty (a stock object of 0 bytes), so its content is always an edit:
    # history, Undo / Redo, saves and the editors (Chapter, Script, Placements) treat it like any other file, and an
    # Undo of its creation leaves it without content, which hides it and keeps it out of builds.

    @property
    def disc_count(self):
        return self.report["assets_count"]

    def attach_new_files(self):
        """Put the project's added files into the in-memory catalog, after the disc's assets."""
        assets = self.report["assets"]
        del assets[self.disc_count:]
        if len(assets) != self.disc_count:
            raise FormatError("The catalog lists fewer assets than it counts")
        new = self.state.get("new_files", {})
        for n, key in enumerate(sorted(new, key=int)):
            meta = new[key]
            if int(key) != self.disc_count + n:
                raise FormatError("Added project files are not numbered after the disc's assets")
            name = meta["name"]
            if meta.get("member_of") is not None:
                # A member (model, texture bank, texture, motion) of a custom character's BML: the catalog entry of
                # the template's member it copies, under the clone (new_characters.py). Its locator stays the
                # template's, so its stock content is read from the disc like the template's.
                root, source = meta["member_of"], meta.get("source")
                if (type(root) is not int or not self.disc_count <= root < int(key) or new.get(str(root), {}).get("kind") != "BML archive"
                        or type(source) is not int or not 0 <= source < self.disc_count
                        or type(meta.get("parent")) is not int or not root <= meta["parent"] < int(key)):
                    raise FormatError(f"Invalid added project file {name!r}")
                entry = copy.deepcopy(assets[source])
                entry.update(id=int(key), name=name, parent=meta["parent"], category="Characters", status="added by the project",
                             evidence=meta.get("note", "Added by this project"), clone_root=root)
                assets.append(entry)
                continue
            if not NEW_FILE_NAME.fullmatch(name) or meta.get("kind") not in NEW_FILE_KINDS:
                raise FormatError(f"Invalid added project file {name!r}")
            if (meta["kind"] == "ADX stream") != name.lower().endswith(".adx"):
                raise FormatError(f"Invalid added project file {name!r}")
            if meta["kind"] in SCENE_FILE_KINDS and meta.get("template") is None:
                raise FormatError(f"Invalid added project file {name!r}")
            category = ("Characters" if meta["kind"] == "BML archive"
                        else "Audio" if meta["kind"] in ("ADX stream", "Music list") else "Cards" if meta["kind"] in ("New cards", "Story Character weapons", "Game rules")
                        else "Scenes" if meta["kind"] in ("New scenes", "New lobbies", "New cities", "Scene culling settings", "Lobby lighting")
                        else "Files" if meta["kind"] == "Imported modpack content"
                        else "NPCs" if meta["kind"] == "Story characters"
                        else "Battles" if meta["kind"] in ("Download quest", "COM decks")
                        else meta.get("category", "Scenes") if meta.get("template") is not None else "Quests")
            assets.append({"id": int(key), "name": name, "kind": meta["kind"], "category": category, "depth": 0, "parent": None,
                           "size": 0, "sha256": sha(b""), "status": "added by the project",
                           "evidence": meta.get("note", "Added by this project"),
                           "locator": [{"op": "file", "path": name, "offset": 0, "size": 0, "new": True}]})
            if meta["kind"] == "BML archive":
                if meta.get("template") is None:
                    raise FormatError(f"Invalid added project file {name!r}")
                assets[-1]["clone_root"] = int(key)
                assets[-1]["clone_template"] = meta["template"]   # catalog.resolve reads the template for its stock

    def is_new_file(self, asset_id):
        return asset_id >= self.disc_count

    def added_file_region_specific(self, asset_id):
        """Generated lists are shared; scene copies inherit their actual template's region requirements."""
        asset = self.report["assets"][asset_id]
        if asset["kind"] in ("ADX stream", "Music list", "COM decks", "Game rules", "Story Character weapons", "Lobby lighting", "New lobbies", "New cities"):
            return False
        template = self.template_of(asset_id)
        if template is not None and asset["kind"] in SCENE_FILE_KINDS + ("Object placement set", "BML archive"):
            return region_specific(self.report["assets"][self.root_id(self.report["assets"][template])]["name"])
        return True  # Story/quest additions still require the source region.

    def template_of(self, asset_id):
        """The disc asset an added new-scene file was copied from (its stock for checks and Restore), or None. The
        slot's template at this point of the history comes from caelum_new_scenes.json (a slot can be made again from
        another stage after an Undo or Remove); the template the entry was first made from is the fallback."""
        if not self.is_new_file(asset_id):
            return None
        meta = self.state.get("new_files", {}).get(str(asset_id))
        if not meta or meta.get("template") is None:
            return None
        from . import new_cities, new_lobbies, new_scenes
        found = new_scenes.template_for(self, meta["name"])
        if found is None:
            found = new_cities.template_for(self, meta["name"])   # caelum_cities.txt: the scene's stock city
        if found is None:
            found = new_lobbies.template_for(self, meta["name"])   # caelum_lobbies.txt: the lobby's based-on card lobby
        return found if found is not None else meta["template"]

    # ---- custom characters (new_characters.py): a disc BML copied under a new file name ----
    # The clone is an added file whose stock is its template. Every member of the template gets a catalog entry of
    # its own under the clone (attach_new_files), so the preview, glTF export / import and texture import work on the
    # clone exactly as on a disc BML, with their edits kept under the clone's entries. The clone's content is the
    # template's file rebuilt around those member edits (clone_bytes).

    def clone_root(self, asset_id):
        """The custom character an asset belongs to (its BML's asset id), or None."""
        return self.report["assets"][asset_id].get("clone_root")

    def clone_members(self, root_id):
        return [a["id"] for a in self.report["assets"][self.disc_count:] if a.get("clone_root") == root_id and a["id"] != root_id]

    def stock_root(self, asset):
        """The disc file that holds an asset's stock content: its own root file, or for a custom character's entry the
        template BML."""
        root_id = self.root_id(asset)
        if self.is_new_file(root_id) and self.report["assets"][root_id].get("clone_root") == root_id:
            return self.state["new_files"][str(root_id)]["template"]
        return root_id

    def stock_file(self, root_id):
        """A whole disc file's stock bytes, kept in the project like every stock copy."""
        key = str(root_id)
        if key not in self.state["stock"]:
            self.state["stock"][key] = self.store(resolve(self.report, root_id, fresh=True))
        return self.object(self.state["stock"][key])

    def clone_appended(self, root_id):
        """A custom character's motions copied from other files (add_clone motions), in entry order."""
        new = self.state.get("new_files", {})
        return [i for i in self.clone_members(root_id) if new.get(str(i), {}).get("appended")]

    def clone_bytes(self, root_id):
        """A custom character's BML as built: the template's file with the clone's edited members put in, the motions
        it copied from other files appended (bml_archive.append_motions; edited ones as edited) and its texture banks
        renumbered (new_characters.own_textures)."""
        from . import new_characters, bml_archive
        template = self.state["new_files"][str(root_id)]["template"]
        appended = self.clone_appended(root_id)
        edited = [i for i in self.clone_members(root_id) if str(i) in self.edits and i not in appended]
        raw = self.parent_bytes(edited[0])[1] if edited else self.stock_file(template)
        if appended:
            new = self.state["new_files"]
            raw = bml_archive.append_motions(raw, [
                (PurePosixPath(self.report["assets"][i]["name"]).name,
                 self.object(self.edits[str(i)]) if str(i) in self.edits else resolve(self.report, new[str(i)]["source"]))
                for i in appended])
        # texture indices of its own, so the game never shares textures between the copy and its template
        return new_characters.own_textures(raw, PurePosixPath(self.report["assets"][root_id]["name"]).name)

    def add_clone(self, path, template_id, note="", motions=()):
        """Add a custom character as one Undo step: the disc BML `template_id` under the new file name `path`, with a
        catalog entry for each of its members. Returns the clone's asset id. A name that is a disc file's or an added
        file's is refused (the runtime finds pack files by file name); a clone that Undo removed is made again under
        its old entries when the template is the same. motions: disc motion members of other files (the template's
        motions the game loads from elsewhere, new_characters.outside_motions), copied into the new BML after its own
        entries: catalog members of the clone like the template's, whose stock is the motion they copy."""
        base = ascii_fold(PurePosixPath(path).name)
        template = self.report["assets"][template_id] if type(template_id) is int and 0 <= template_id < self.disc_count else None
        if (template is None or template["kind"] != "BML archive" or template["depth"] != 0 or len(template["locator"]) != 1
                or template["locator"][0]["op"] != "file"):
            raise FormatError("A custom character starts from a whole BML file on the disc")
        if not NEW_FILE_NAME.fullmatch(path) or not path.lower().endswith(".bml") or "/" in path:
            raise FormatError(f"Invalid new file {path!r}")
        if base in {ascii_fold(PurePosixPath(a["name"]).name) for a in self.report["assets"][:self.disc_count] if a["depth"] == 0}:
            raise FormatError(f"{path} is the name of a file on the disc; a new file needs its own name")
        data = self.stock_file(template_id)   # the template's stock copy, also kept for builds
        new = self.state.setdefault("new_files", {})
        existing = next((a for a in self.report["assets"][self.disc_count:] if a["depth"] == 0 and ascii_fold(PurePosixPath(a["name"]).name) == base), None)
        changes = dict(self.edits)
        if existing is not None:
            meta = new[str(existing["id"])]
            if self.new_file_present(existing["id"]) or existing["kind"] != "BML archive" or existing["name"] != path:
                raise FormatError(f"{path} already exists in this project")
            if meta.get("template") != template_id:
                raise FormatError(f"{path} was used before in this project for another character; choose another name")
            changes[str(existing["id"])] = self.store(data)
            self.change(changes)
            return existing["id"]
        members = []   # the template's whole member tree, parents before children
        pending = [template_id]
        while pending:
            parent = pending.pop(0)
            for asset in self.report["assets"][:self.disc_count]:
                if asset["parent"] == parent:
                    members.append(asset);pending.append(asset["id"])
        root_id = len(self.report["assets"])
        ids = {template_id: root_id}
        for n, asset in enumerate(members):
            ids[asset["id"]] = root_id + 1 + n
        new[str(root_id)] = {"name": path, "kind": "BML archive", "note": note, "template": template_id, "category": "Characters"}
        self.state["stock"][str(root_id)] = self.store(b"")
        prefix = template["name"]
        for asset in members:
            name = path + asset["name"][len(prefix):] if asset["name"].startswith(prefix) else f"{path}/{asset['name']}"
            new[str(ids[asset["id"]])] = {"name": name, "kind": asset["kind"], "note": note, "member_of": root_id,
                                          "source": asset["id"], "parent": ids[asset["parent"]]}
        next_id = root_id + 1 + len(members)
        for motion_id in motions:
            motion = self.report["assets"][motion_id] if type(motion_id) is int and 0 <= motion_id < self.disc_count else None
            if motion is None or motion["kind"] != "Ninja motion":
                raise FormatError("Only motion members of disc BML files can be copied into a custom character")
            new[str(next_id)] = {"name": f"{path}/{motion['name']}", "kind": "Ninja motion", "note": note, "member_of": root_id,
                                 "source": motion_id, "parent": root_id, "appended": True}
            next_id += 1
        changes[str(root_id)] = self.store(data)
        self.attach_new_files()
        self.change(changes)
        return root_id

    def new_file_present(self, asset_id):
        root = self.report["assets"][asset_id].get("clone_root") if 0 <= asset_id < len(self.report["assets"]) else None
        if root is not None and root != asset_id:
            return str(root) in self.edits   # a custom character's member exists while its BML does
        """An added file exists at the current point of the history (it has content)."""
        return self.is_new_file(asset_id) and str(asset_id) in self.edits

    def add_files(self, files, edits=None, note="", start=None):
        """Add new files [(path, kind, bytes[, {"template": disc asset id, "category": tab}])] as one Undo step, with
        optional edits {asset id: bytes} of existing files in the same step. Returns their asset ids. A template marks a
        new-scene file: a copy of that disc file, which stays its stock (Reader, baseline) while its own stock is empty. A path that already exists (on the disc or added before)
        or whose file name is any disc file's name is refused: the runtime finds pack files by file name. Every file
        is checked before anything changes. start: the edits {asset id: object digest} the step starts from in place of
        the current ones (an import that also removes edits)."""
        disc_names = {ascii_fold(PurePosixPath(a["name"]).name) for a in self.report["assets"][:self.disc_count] if a["depth"] == 0}
        added = {ascii_fold(PurePosixPath(a["name"]).name): a for a in self.report["assets"][self.disc_count:]}
        plan, seen, next_id = [], set(), len(self.report["assets"])
        for path, kind, data, *extra in files:
            base = ascii_fold(PurePosixPath(path).name)
            extra = dict(extra[0]) if extra else {}
            if not NEW_FILE_NAME.fullmatch(path) or kind not in NEW_FILE_KINDS or (kind == "ADX stream") != path.lower().endswith(".adx"):
                raise FormatError(f"Invalid new file {path!r}")
            if kind == "BML archive" or path.lower().endswith(".bml"):
                raise FormatError(f"Invalid new file {path!r}")   # custom characters are made by add_clone
            template = extra.get("template")
            if (kind in SCENE_FILE_KINDS and template is None) or (template is not None and kind not in SCENE_FILE_KINDS + ("Object placement set",)) or set(extra) - {"template", "category"}:
                raise FormatError(f"Invalid new file {path!r}")
            if template is not None:
                source = self.report["assets"][template] if type(template) is int and 0 <= template < self.disc_count else None
                if source is None or source["kind"] != kind or source["depth"] != 0 or len(source["locator"]) != 1:
                    raise FormatError(f"{path}: the template must be a whole disc file of the same kind")
            if not data:
                raise FormatError(f"{path}: a new file cannot be empty")
            if base in disc_names:
                raise FormatError(f"{PurePosixPath(path).name} is the name of a file on the disc; a new file needs its own name")
            if base in seen:
                raise FormatError(f"{path} is listed twice")
            seen.add(base)
            existing = added.get(base)
            if existing is not None:
                if self.new_file_present(existing["id"]) or existing["name"] != path or existing["kind"] != kind:
                    raise FormatError(f"{path} already exists in this project")
                if (self.state["new_files"][str(existing["id"])].get("template") is None) != (template is None):
                    raise FormatError(f"{path} already exists in this project")
                plan.append((existing["id"], None, data))   # re-created after an Undo removed it: the same entry
            else:
                plan.append((next_id, (path, kind, extra), data));next_id += 1
        for asset_id in (edits or {}):
            if self.is_new_file(asset_id) and not self.new_file_present(asset_id):
                raise FormatError("An edit names an added file that no longer exists")
            self.editable_asset(asset_id)
        changes = dict(self.edits if start is None else start)
        new = self.state.setdefault("new_files", {})
        empty = self.store(b"")
        for asset_id, entry, data in plan:
            if entry is not None:
                new[str(asset_id)] = {"name": entry[0], "kind": entry[1], "note": note, **entry[2]}
                self.state["stock"][str(asset_id)] = empty
            changes[str(asset_id)] = self.store(data)
        self.attach_new_files()
        for asset_id, data in (edits or {}).items():
            if not self.is_new_file(asset_id):
                self.baseline(asset_id)   # the disc file's stock copy, for builds
            changes[str(asset_id)] = self.store(data)
        self.change(changes)
        return [asset_id for asset_id, _, _ in plan]

    def rebind(self, source):
        with Disc(source) as disc:
            for key in ("disc_id", "revision", "fst_sha256", "header_sha256"):
                if disc.identity[key] != self.report["identity"][key]:
                    raise FormatError("Different source profile; project rebase is not supported")
        self.report["source"] = str(Path(source).resolve())
        self.state["source"] = self.report["source"]
        from .quest_sets import repair_scene_sets
        repair_scene_sets(self)

    def bank_asset(self, asset_id):
        if not 0 <= asset_id < len(self.report["assets"]):
            raise FormatError("Invalid asset ID")
        asset = self.report["assets"][asset_id]
        if asset["kind"] != "GVM texture bank":
            raise FormatError("Select a GVM bank or one of its textures")
        if any(s["op"] not in ("file", "prs", "encrypted_prs", "bml", "slice", "pae") for s in asset["locator"]):
            raise FormatError("Unsupported stock locator")
        return asset

    def loose_texture(self, asset):
        """A texture stored directly as an AFS member (a GVR, as the character texture archives pl?tex.afs hold), or a
        GVR file of its own on the disc (f032_uzu.GVR, indtex.gvr, nk_h032_fish*.GVR); .gvp files are palettes."""
        if asset["kind"] != "GX texture/palette":
            return False
        if asset["parent"] is None:
            return asset["depth"] == 0 and asset["name"].lower().endswith(".gvr")
        return self.report["assets"][asset["parent"]]["kind"] == "AFS archive"

    def pae_file(self, asset):
        """An AE package (.pae, a disc file) edited as a whole: its animation layer (pae_anim, the UI Layout editor)."""
        return asset["kind"] == "PAE 2D package" and [s["op"] for s in asset["locator"]] == ["file"]

    def model_file(self, asset):
        """A whole model file, edited as a whole by character imports: a root .nj or model REL on the disc, or a model
        member of a root BML archive (the archive is rebuilt around it, bml_archive); also the player motion library
        PlyMotionData.rlc (motion_writer), written whole by a character import with animations."""
        from .motion_catalog import is_library, is_town
        if is_library(asset):
            return len(asset["locator"]) == 1 and asset["locator"][0]["op"] == "file"
        if is_town(asset):   # the town NPC motion REL inside PlyMotionNpcTown.cpt (re-encrypted with its key on build)
            return [s["op"] for s in asset["locator"]] == ["file", "encrypted_prs"]
        if (asset["kind"] == "Ninja motion" and asset["depth"] == 0 and len(asset["locator"]) == 1 and asset["locator"][0]["op"] == "file"
                and asset["name"].lower().startswith("scene/") and asset["name"].lower().endswith("s.njm")):
            return True   # a scene sky's motion (Scene/<stem>s.njm), written whole by a sky import (scene_sky)
        steps = asset["locator"]
        if (asset["kind"] in ("Ninja model", "Ninja motion") and asset["depth"] == 2 and [s["op"] for s in steps] == ["file", "slice", "bml"]
                and steps[1].get("container") == "gsl" and steps[2].get("part") == "model"):
            return True   # Episode I&II: a model / motion member of a BML inside an area GSL (an enemy's archive): both rebuilt
        if asset["kind"] == "Ninja motion" and asset["depth"] == 1:   # an NPC's own motion member of a BML (motion_writer.encode_nmdm)
            steps = asset["locator"]
            return len(steps) == 2 and steps[0]["op"] == "file" and steps[1]["op"] == "bml" and steps[1].get("part") == "model"
        if asset["kind"] not in ("Ninja model", "Data REL (variant unresolved)"):
            return False
        steps = asset["locator"]
        if asset["depth"] == 0:
            return len(steps) == 1 and steps[0]["op"] == "file"
        if (asset["kind"] == "Ninja model" and asset["depth"] == 1 and len(steps) == 2 and steps[0]["op"] == "file"
                and steps[1]["op"] == "slice" and asset["parent"] is not None
                and self.report["assets"][asset["parent"]]["kind"] == "AFS archive"):
            return True   # a model member of a root AFS (character proportion shapes, plZsmpnj.afs): the AFS is rebuilt
        if asset["kind"] == "Ninja model" and asset["depth"] == 1 and [s["op"] for s in steps] == ["file", "prs"]:
            return True   # a PRS-packed model file on the disc (yasi_yasi_gj.prs): packed again on build
        if (asset["kind"] == "Ninja model" and asset["depth"] == 2 and [s["op"] for s in steps] == ["file", "slice", "prs"]
                and self.report["assets"][self.report["assets"][asset["parent"]]["parent"]]["kind"] == "AFS archive"):
            return True   # a PRS-packed model member of a root AFS (ItemModel.afs): repacked, then the AFS is rebuilt
        return (asset["depth"] == 1 and len(steps) == 2 and steps[0]["op"] == "file" and steps[1]["op"] == "bml"
                and steps[1].get("part") == "model")

    def import_model_files(self, files):
        """Several whole model files as one Undo step (character proportion shapes: base part + shape members)."""
        changes = dict(self.edits)
        for asset_id, data in files:
            asset = self.report["assets"][asset_id]
            if not self.model_file(asset):
                raise FormatError("Only whole model files on the disc, model members of a BML or of an AFS can be replaced")
            if data == self.baseline(asset_id):
                changes.pop(str(asset_id), None)
            else:
                changes[str(asset_id)] = self.store(data)
        if changes != self.edits:
            self.change(changes)

    def import_model_file(self, asset_id, data):
        """Replace a whole model file (character_import: moved vertices / UVs in place, or the chunk model written again
        when triangles were added or removed, which changes the size)."""
        asset = self.report["assets"][asset_id]
        if not self.model_file(asset):
            raise FormatError("Only whole model files on the disc or model members of a BML can be replaced")
        self.baseline(asset_id)
        current = self.object(self.edits[str(asset_id)]) if str(asset_id) in self.edits else self.baseline(asset_id)
        if data == current:
            return
        changes = dict(self.edits)
        if data == self.baseline(asset_id):
            changes.pop(str(asset_id), None)
        else:
            changes[str(asset_id)] = self.store(data)
        self.change(changes)

    @staticmethod
    def scene_file(asset):
        from .scene_lighting import FILES as lighting_files
        from .quest_sets import is_set
        from .quest_script import is_script
        from .chapter_descriptor import is_descriptor
        return ((asset['kind'] in ('Scene render/set REL','Scene collision REL','Texture animation','Quest placement data') or asset['name'].lower() in lighting_files
                 or is_set(asset) or is_script(asset) or is_descriptor(asset))
                and asset['depth']==0 and len(asset['locator'])==1 and asset['locator'][0]['op']=='file')

    @staticmethod
    def gsl_member_file(asset):
        """An Episode I&II GSL member edited as a whole file: a placement set or quest script inside an area or set
        archive (gsl_set_enemy.gsl, gsl_aforest01.gsl, ...). Its GSL is rebuilt around it (parent_bytes, gsl.rebuild);
        the game reads the archive's copy while the archive is open (pso_ep3_caelum_modkit_ep12.md section 9)."""
        from .quest_sets import is_set
        from .quest_script import is_script
        steps = asset.get("locator") or []
        return (asset.get("depth") == 1 and len(steps) == 2 and steps[1].get("container") == "gsl" and steps[1].get("op") == "slice"
                and (is_set(asset) or is_script(asset)))

    def editable_asset(self, asset_id):
        if not 0 <= asset_id < len(self.report["assets"]):
            raise FormatError("Invalid asset ID")
        asset = self.report["assets"][asset_id]
        # Added scenes also carry sky motion/data companions. These whole-file
        # template copies must survive save/reopen even without a payload editor.
        if self.is_new_file(asset_id) and asset['kind'] in SCENE_FILE_KINDS and self.template_of(asset_id) is not None:
            return asset
        if asset.get("clone_root") == asset_id:   # a custom character's BML (its members go through the checks below)
            return asset
        if palettes.is_asset(asset) or self.loose_texture(asset) or self.model_file(asset) or self.scene_file(asset) or self.gsl_member_file(asset) or self.pae_file(asset):
            return asset
        from . import card_art
        if card_art.is_archive(asset):   # card art: a manifest of replacement PNGs, never the archive itself
            return asset
        if (asset["kind"] == "Card definitions" and asset["depth"] > 0) or asset["kind"] == "Card text" or is_ai_asset(asset) or maps.kind(asset) or adx.is_asset(asset) or musyx.kind(asset) or text_archive.kind(asset) or dice_text.kind(asset) or shop_text.kind(asset):
            return asset
        if music_catalog.is_episode(asset):   # character episode script: its music cues (Audio tab)
            return asset
        from . import particle_tables
        if particle_tables.is_asset(asset):   # particleentry*.dat: whole-record field edits (Parameters tab)
            return asset
        if asset["kind"] in ("New cards", "New scenes", "New lobbies", "New cities", "Music list", "COM decks", "Game rules", "Story Character weapons", "Lobby lighting", "Download quest", "Scene culling settings", "Imported modpack content", "Story characters") and self.is_new_file(asset_id):   # new_cards / new_scenes / new_lobbies lists, download quests
            return asset
        return self.bank_asset(asset_id)

    def texture_target(self, asset_id):
        asset = self.report["assets"][asset_id]
        if palettes.is_asset(asset):
            return asset_id, 0
        if self.loose_texture(asset):
            return asset_id, 0   # edited as a one-entry bank (textures.single_bank)
        if asset["kind"] != "GX texture/palette" or asset["parent"] is None:
            raise FormatError("Select an individual texture inside a supported GVM bank")
        bank = self.bank_asset(asset["parent"])
        return bank["id"], asset["locator"][-1]["ordinal"]

    def root_id(self, asset):
        while asset["parent"] is not None:
            asset = self.report["assets"][asset["parent"]]
        return asset["id"]

    def baseline(self, bank_id):
        template = self.template_of(bank_id)
        if template is not None:   # a new-scene file: its template's stock
            if self.report["assets"][bank_id].get("clone_root") == bank_id:
                return self.stock_file(template)   # a custom character's BML: the whole template file
            return self.baseline(template)
        meta = self.state.get("new_files", {}).get(str(bank_id), {})
        if meta.get("appended"):   # a custom character's motion copied from another file: that motion is its stock
            return self.baseline(meta["source"])
        asset = self.editable_asset(bank_id)
        root_id = self.stock_root(asset)
        key = str(root_id)
        if key not in self.state["stock"]:
            raw = resolve(self.report, root_id, fresh=True)
            self.state["stock"][key] = self.store(raw)
        digest = self.state["stock"][key]
        # Always read/hash the authoritative project object before reusing a
        # decoded layer: caching must not hide object corruption or replacement.
        data = self.object(digest)
        from .asset_service import service
        steps = asset["locator"][1:]
        for i,step in enumerate(steps):
            cache_key = ('project-baseline',str(self.root),digest,json.dumps(steps[:i+1],sort_keys=True))
            decoded = service.get(cache_key)
            if decoded is None:
                decoded = self.unwrap(data,step)
                service.put(cache_key,decoded)
            data = decoded
        if sha(data) != asset["sha256"]:
            raise FormatError("Stock asset does not match catalog")
        return data

    @staticmethod
    def unwrap(data, step):
        from .formats import span, bml_decode, pae_payload
        if step["op"] == "slice":
            return span(data, step["offset"], step["size"])
        if step["op"] == "bml":
            return bml_decode(span(data, step["offset"], step["size"]), step["expected"])
        if step["op"] == "pae":
            return pae_payload(data)
        if step["op"] == "prs":
            return prs_decode(data, step["start"])[0]
        if step["op"] == "encrypted_prs":
            from psocrypt import V2
            decoded = prs_decode(V2(int.from_bytes(data[4:8], "big")).crypt(data[8:]))[0]
            if len(decoded) != int.from_bytes(data[:4], "big"):
                raise FormatError("Encrypted size mismatch")
            return decoded
        raise FormatError("Unsupported writer wrapper")

    def bank_bytes(self, bank_id, stock=False):
        if palettes.is_asset(self.report['assets'][bank_id]):
            raw = self.object(self.edits[str(bank_id)]) if not stock and str(bank_id) in self.edits else self.baseline(bank_id)
            palettes.layout(raw)
            return raw
        if self.loose_texture(self.report["assets"][bank_id]):
            from .textures import single_bank
            if not stock and str(bank_id) in self.edits:
                return self.object(self.edits[str(bank_id)])
            return single_bank(self.baseline(bank_id))
        self.bank_asset(bank_id)
        if not stock and str(bank_id) in self.edits:
            return self.object(self.edits[str(bank_id)])
        return self.baseline(bank_id)

    def card_baseline(self, asset_id):
        from .cards import profile, normalize
        asset = self.editable_asset(asset_id)
        if asset["kind"] != "Card definitions":
            raise FormatError("Select a decoded card definition table")
        native = self.baseline(asset_id)
        parent = self.object(self.state["stock"][str(self.root_id(asset))])
        region = profile(self.report, asset, parent)
        if not hasattr(self, "_card_cache"):
            self._card_cache = {}
        key = (asset_id, sha(parent), region)
        if key not in self._card_cache:
            self._card_cache[key] = normalize(native, region)
        return self._card_cache[key]

    def card_bytes(self, asset_id):
        from .cards import validate
        from .modpack_import import imported_base
        baseline = imported_base(self, asset_id) or self.card_baseline(asset_id)
        current = self.object(self.edits[str(asset_id)]) if str(asset_id) in self.edits else baseline
        validate(baseline, current)
        return current

    def text_baseline(self, asset_id):
        from .card_text import profile
        asset = self.editable_asset(asset_id)
        if asset["kind"] != "Card text":
            raise FormatError("Select a TextCard language file in Text")
        data = self.baseline(asset_id)
        profile(self.report, asset, data)
        return data

    def text_bytes(self, asset_id):
        from .card_text import validate, language
        from .modpack_import import imported_base
        stock = imported_base(self, asset_id) or self.text_baseline(asset_id)
        current = self.object(self.edits[str(asset_id)]) if str(asset_id) in self.edits else stock
        validate(stock, current, language(self.report["assets"][asset_id]))
        return current

    def edit_card_text(self, asset_id, card_id, page_index, text):
        from .card_text import update, language
        stock, current = self.text_baseline(asset_id), self.text_bytes(asset_id)
        updated = update(stock, current, language(self.report["assets"][asset_id]), card_id, page_index, text)
        self._change_card(asset_id, stock, current, updated)

    def restore_card_text(self, asset_id, card_id):
        from .card_text import STRIDE, COUNT
        if type(card_id) is not int or not 1 <= card_id < COUNT:
            raise FormatError("Unknown card-text ID")
        stock, current = self.text_baseline(asset_id), self.text_bytes(asset_id)
        start = (card_id-1)*STRIDE
        updated = current[:start] + stock[start:start+STRIDE] + current[start+STRIDE:]
        self._change_card(asset_id, stock, current, updated)

    def edit_card(self, asset_id, card_id, changes):
        from .cards import update
        stock = self.card_baseline(asset_id)
        current = self.card_bytes(asset_id)
        updated = update(current, card_id, changes)
        self._change_card(asset_id, stock, current, updated)

    def ai_baseline(self, asset_id):
        from .ai_parameters import profile
        asset = self.editable_asset(asset_id)
        data = self.baseline(asset_id)
        profile(self.report, asset, data)
        return data

    def ai_bytes(self, asset_id):
        from .ai_parameters import validate
        stock = self.ai_baseline(asset_id)
        current = self.object(self.edits[str(asset_id)]) if str(asset_id) in self.edits else stock
        validate(stock, current)
        return current

    def edit_ai(self, asset_id, record_index, changes):
        from .ai_parameters import update
        stock, current = self.ai_baseline(asset_id), self.ai_bytes(asset_id)
        self._change_card(asset_id, stock, current, update(current, record_index, changes))

    def restore_ai(self, asset_id, record_index, ident=None):
        from .ai_parameters import records, update
        stock, current = self.ai_baseline(asset_id), self.ai_bytes(asset_id)
        rows = records(stock)
        if type(record_index) is not int or not 0 <= record_index < len(rows):
            raise FormatError("Select an existing AI parameter set")
        row = rows[record_index]
        if ident is None:
            start, length = row["offset"], 24+len(row["weights"])*2
            updated = current[:start]+stock[start:start+length]+current[start+length:]
        else:
            from .ai_parameters import recipe_start
            if type(ident) is not int or not 0 <= ident < recipe_start(row["faction"]):
                raise FormatError("Select an editable parameter")
            updated = update(current, record_index, {ident: row["weights"][ident]})
        self._change_card(asset_id, stock, current, updated)

    def particle_baseline(self, asset_id):
        from .particle_tables import is_asset, records, first_id
        asset = self.editable_asset(asset_id)
        if not is_asset(asset):
            raise FormatError("Select a particle table (particleentry*.dat)")
        data = self.baseline(asset_id)
        records(data, first_id(asset))
        return data

    def particle_bytes(self, asset_id):
        from .particle_tables import validate
        stock = self.particle_baseline(asset_id)
        current = self.object(self.edits[str(asset_id)]) if str(asset_id) in self.edits else stock
        validate(stock, current)
        return current

    def edit_particle(self, asset_id, record_index, changes):
        from .particle_tables import update, validate
        stock, current = self.particle_baseline(asset_id), self.particle_bytes(asset_id)
        updated = update(current, record_index, changes)
        validate(stock, updated)
        self._change_card(asset_id, stock, current, updated)

    def restore_particle(self, asset_id, record_index):
        from .particle_tables import restore
        stock, current = self.particle_baseline(asset_id), self.particle_bytes(asset_id)
        self._change_card(asset_id, stock, current, restore(stock, current, record_index))

    def _change_card(self, asset_id, stock, current, updated):
        from .modpack_import import imported_base
        stock = imported_base(self, asset_id) or stock
        if updated == current:
            return
        edits = dict(self.edits)
        if updated == stock:
            edits.pop(str(asset_id), None)
        else:
            edits[str(asset_id)] = self.store(updated)
        self.change(edits)

    def audio_baseline(self, asset_id):
        asset = self.editable_asset(asset_id)
        if not adx.is_asset(asset):
            raise FormatError("Select a standalone .adx stream in Audio")
        if self.is_new_file(asset_id):
            # An added track has no disc copy: its current stream is the template for re-imports and loop changes.
            if not self.new_file_present(asset_id):
                raise FormatError("This added track was removed (Undo); Redo brings it back")
            return self.object(self.edits[str(asset_id)])
        return self.baseline(asset_id)

    def audio_bytes(self, asset_id):
        stock = self.audio_baseline(asset_id)
        return self.object(self.edits[str(asset_id)]) if str(asset_id) in self.edits else stock

    def export_audio(self, asset_id):
        return adx.to_wav(self.audio_bytes(asset_id))

    def audio_loop(self, asset_id):
        """(loop start or None, loop end or None, length, rate) of the current stream."""
        meta = adx.info(self.audio_bytes(asset_id))
        return (*(meta["loop"] or (None, None)), meta["samples"], meta["rate"])

    def set_audio_loop(self, asset_id, text):
        stock, current = self.audio_baseline(asset_id), self.audio_bytes(asset_id)
        self._change_card(asset_id, stock, current, adx.set_loop(current, adx.parse_time(text, adx.info(current)["rate"])))

    def import_audio(self, asset_id, wav):
        stock, current = self.audio_baseline(asset_id), self.audio_bytes(asset_id)
        meta = adx.info(current)
        wav, self.import_note = adx.conform(wav, meta["channels"], meta["rate"])
        parsed = adx.parse_wav(wav)
        # Re-importing unchanged samples must not re-encode (and lose quality).
        if parsed["pcm"] == adx.decode(current) and parsed["channels"] == meta["channels"] and parsed["rate"] == meta["rate"] \
                and (parsed["loop"] or meta["loop"]) == meta["loop"]:
            return False
        self._change_card(asset_id, stock, current, adx.from_wav(stock, wav))
        return True

    def fixed_text_bytes(self, asset_id):
        """(stock, current, which, language letter) of a TextDice/TextState file, validated."""
        spec = dice_text.kind(self.report["assets"][asset_id])
        if not spec:
            raise FormatError("Select a TextDice or TextState file in Text")
        stock = self.baseline(asset_id)
        dice_text.fields(stock, spec[0])
        current = self.object(self.edits[str(asset_id)]) if str(asset_id) in self.edits else stock
        if current != stock:
            dice_text.validate(stock, current, *spec)
        return stock, current, spec[0], spec[1]

    def edit_fixed_text(self, asset_id, key, text):
        stock, current, which, lang = self.fixed_text_bytes(asset_id)
        self._change_card(asset_id, stock, current, dice_text.update(stock, current, which, lang, key, text))

    def restore_fixed_text(self, asset_id, key):
        stock, current, which, _ = self.fixed_text_bytes(asset_id)
        self._change_card(asset_id, stock, current, dice_text.restore(stock, current, which, key))

    def shop_text_bytes(self, asset_id):
        """(stock, current, language) of a TextShop<Language>.rel, validated as a canonical rebuild."""
        lang = shop_text.kind(self.report["assets"][asset_id])
        if not lang:
            raise FormatError("Select a TextShop<Language>.rel in Text")
        stock = self.baseline(asset_id)
        shop_text.layout(stock)
        current = self.object(self.edits[str(asset_id)]) if str(asset_id) in self.edits else stock
        if current != stock:
            shop_text.validate(stock, current, lang)
        return stock, current, lang

    def edit_shop_text(self, asset_id, key, text):
        stock, current, lang = self.shop_text_bytes(asset_id)
        self._change_card(asset_id, stock, current, shop_text.update(stock, current, lang, key, text))

    def restore_shop_text(self, asset_id, key):
        stock, current, _ = self.shop_text_bytes(asset_id)
        self._change_card(asset_id, stock, current, shop_text.restore(stock, current, key))

    def ui_text_pair(self, asset_id):
        """Asset IDs (pr2, pr3) of the decoded main UI text archive of this language."""
        spec = text_archive.kind(self.report["assets"][asset_id])
        if not spec:
            raise FormatError("Select a decoded Text<Language>.pr2 or .pr3 in Text")
        found = {}
        for asset in self.report["assets"]:
            other = text_archive.kind(asset)
            if other and other[1] == spec[1]:
                if other[0] in found:
                    raise FormatError("Ambiguous UI text archive")
                found[other[0]] = asset["id"]
        if set(found) != {"pr2", "pr3"}:
            raise FormatError("UI text archive is missing its relocation table")
        return found["pr2"], found["pr3"]

    def ui_text_bytes(self, asset_id, stock=False):
        """(stock pr2, stock pr3, current pr2, current pr3, language), validated as a canonical rebuild."""
        pair = self.ui_text_pair(asset_id)
        base = [self.baseline(i) for i in pair]
        text_archive.layout(*base)
        current = [b if stock or str(i) not in self.edits else self.object(self.edits[str(i)]) for i, b in zip(pair, base)]
        lang = text_archive.kind(self.report["assets"][asset_id])[1]
        if current != base:
            text_archive.validate(*base, *current, lang)
        return base[0], base[1], current[0], current[1], lang

    def _set_ui_text(self, asset_id, pr2, pr3):
        edits = dict(self.edits)
        for ident, data in zip(self.ui_text_pair(asset_id), (pr2, pr3)):
            if data == self.baseline(ident):
                edits.pop(str(ident), None)
            else:
                edits[str(ident)] = self.store(data)
        if edits != self.edits:
            self.change(edits)

    def edit_ui_text(self, asset_id, group, index, text):
        s2, s3, c2, c3, lang = self.ui_text_bytes(asset_id)
        self._set_ui_text(asset_id, *text_archive.update(s2, s3, c2, c3, lang, group, index, text))

    def restore_ui_text(self, asset_id, group, index):
        s2, s3, c2, c3, _ = self.ui_text_bytes(asset_id)
        self._set_ui_text(asset_id, *text_archive.restore(s2, s3, c2, c3, group, index))

    def sound_pair(self, asset_id):
        """Asset IDs (sdir, samp) of the group holding this sound.bin member."""
        spec = musyx.kind(self.report["assets"][asset_id])
        if not spec:
            raise FormatError("Select a sound group's .samp or .sdir in Audio")
        found = {}
        for asset in self.report["assets"]:
            other = musyx.kind(asset)
            if other and other[1] == spec[1]:
                found[other[0]] = asset["id"]
        if set(found) != {"sdir", "samp"}:
            raise FormatError("Sound group is missing its sample directory or data")
        return found["sdir"], found["samp"]

    def sound_bytes(self, asset_id, stock=False):
        pair = self.sound_pair(asset_id)
        data = [self.baseline(i) if stock or str(i) not in self.edits else self.object(self.edits[str(i)]) for i in pair]
        musyx.validate_pair(*data)
        return data

    def sound_samples(self, asset_id):
        sdir, samp = self.sound_bytes(asset_id)
        stock = self.sound_bytes(asset_id, stock=True)
        rows, originals = musyx.samples(sdir), musyx.samples(stock[0])
        from . import game_profiles
        hints = musyx.names(musyx.kind(self.report["assets"][asset_id])[1], ep12=game_profiles.is_ep12(self.report))
        for row, original in zip(rows, originals):
            hint = hints.get(str(row["id"]), {})
            row["fx"], row["callers"] = hint.get("fx", []), hint.get("callers", [])
            size = musyx.frames_size(row["samples"])
            before = musyx.frames_size(original["samples"])
            row["modified"] = (samp[row["offset"]:row["offset"]+size] != stock[1][original["offset"]:original["offset"]+before]
                               or (row["samples"], row["loop_start"], row["loop_length"]) != (original["samples"], original["loop_start"], original["loop_length"]))
        return rows

    def export_sound(self, asset_id, index):
        return musyx.to_wav(*self.sound_bytes(asset_id), index)

    def _set_sound(self, asset_id, data):
        pair = self.sound_pair(asset_id)
        stock = self.sound_bytes(asset_id, stock=True)
        edits = dict(self.edits)
        for ident, new, old in zip(pair, data, stock):
            edits.pop(str(ident), None)
        if list(data) != list(stock):
            for ident, new in zip(pair, data):
                edits[str(ident)] = self.store(new)
        self.change(edits)

    def set_sound_loop(self, asset_id, index, text):
        sdir, samp = self.sound_bytes(asset_id)
        row = next((r for r in musyx.samples(sdir) if r["index"] == index), None)
        if row is None:
            raise FormatError("Select an existing sample")
        self._set_sound(asset_id, musyx.set_loop(sdir, samp, index, adx.parse_time(text, row["rate"])))

    def import_sound(self, asset_id, index, wav):
        sdir, _ = self.sound_bytes(asset_id)
        row = next((r for r in musyx.samples(sdir) if r["index"] == index), None)
        if row is None:
            raise FormatError("Select an existing sample")
        wav, self.import_note = adx.conform(wav, 1, row["rate"])
        self._set_sound(asset_id, musyx.replace(*self.sound_bytes(asset_id), index, wav))

    def restore_sound(self, asset_id, index):
        stock = self.sound_bytes(asset_id, stock=True)
        rows = musyx.samples(stock[0])
        if not 0 <= index < len(rows):
            raise FormatError("Select an existing sample")
        row = rows[index]
        wav = musyx.to_wav(*stock, index)
        sdir, samp = musyx.replace(*self.sound_bytes(asset_id), index, wav)
        # Put the exact stock bytes back rather than a re-encoding, then the exact parameters.
        current = next(r for r in musyx.samples(sdir) if r["index"] == index)
        size = musyx.frames_size(row["samples"])
        samp = samp[:current["offset"]] + stock[1][row["offset"]:row["offset"]+size] + samp[current["offset"]+size:]
        sdir = bytearray(sdir)
        sdir[row["params"]:row["params"]+40] = stock[0][row["params"]:row["params"]+40]
        sdir[index*musyx.ENTRY+0x10:index*musyx.ENTRY+0x1C] = stock[0][index*musyx.ENTRY+0x10:index*musyx.ENTRY+0x1C]
        self._set_sound(asset_id, (bytes(sdir), samp))

    def download_map(self, asset_id):
        """The language of an added download quest (download_quests.py): a map with no selection index row, else None."""
        from . import download_quests as dq
        return dq.language_of(self, asset_id)

    def map_baseline(self, asset_id):
        if self.download_map(asset_id) is not None:   # the map as New Quest made it
            from . import download_quests as dq
            return dq.stock(self, asset_id)
        asset = self.editable_asset(asset_id)
        spec = maps.kind(asset)
        if not spec:
            raise FormatError("Select a supported battle map/index")
        raw = self.baseline(asset_id)
        maps.profile(self.report, asset, raw)
        return maps.unpack(raw, spec[0])

    def map_bytes(self, asset_id):
        lang = self.download_map(asset_id)
        if lang is not None:   # texts, dialogue, rewards, kind and stage are a download quest's own (masked)
            from . import download_quests as dq, opponents
            stock, current = dq.stock(self, asset_id), dq.current(self, asset_id)
            maps.validate(dq.masked(stock, current), current, "map", opponents.name_language(self.report, lang))
            return current
        stock = self.map_baseline(asset_id)
        current = self.object(self.edits[str(asset_id)]) if str(asset_id) in self.edits else stock
        spec=maps.kind(self.report["assets"][asset_id])
        from . import opponents
        maps.validate(stock, current, spec[0], opponents.name_language(self.report,spec[1]))
        return current

    def map_asset(self, path):
        found = [a for a in self.report["assets"] if maps.kind(a) and a["locator"][0]["path"] == path]
        if len(found) != 1:
            raise FormatError("Missing or ambiguous paired map resource")
        return found[0]["id"]

    def map_pair(self, asset_id):
        if self.download_map(asset_id) is not None:
            return None, self.map_bytes(asset_id), None
        spec = maps.kind(self.report["assets"][asset_id])
        if not spec or spec[0] != "map":
            raise FormatError("Select a map definition")
        index_id = self.map_asset(f"CardBattleMap/mapinf_{spec[1]}.bin")
        stock, stock_index = self.map_baseline(asset_id), self.map_baseline(index_id)
        maps.check_pair(stock, stock_index)
        current, index = self.map_bytes(asset_id), self.map_bytes(index_id)
        info, row = maps.check_pair(current, index)
        return index_id, current, index

    def _change_maps(self, changes):
        edits = dict(self.edits)
        downloads = {k: v for k, v in changes.items() if self.download_map(k) is not None}
        if downloads:   # whole PRS files, never dropped (an added file's edit is its content); other languages follow
            from . import download_quests as dq
            for asset_id, packed in dq.store_edits(self, downloads).items():
                edits[str(asset_id)] = self.store(packed)
            changes = {k: v for k, v in changes.items() if k not in downloads}
        for asset_id, data in changes.items():
            stock = self.map_baseline(asset_id)
            if data == stock:
                edits.pop(str(asset_id), None)
            else:
                edits[str(asset_id)] = self.store(data)
        if edits != self.edits:
            self.change(edits)

    def edit_map_tile(self, asset_id, x, y, value):
        index_id, current, index = self.map_pair(asset_id)
        if index is None:
            self._change_maps({asset_id: maps.edit_definition(self.map_baseline(asset_id), current, x, y, value)})
            return
        changed, changed_index = maps.edit(self.map_baseline(asset_id), current, index, x, y, value)
        self._change_maps({asset_id: changed, index_id: changed_index})

    def edit_map_rules(self, asset_id, values):
        from . import battle_rules as rules
        _, current, _ = self.map_pair(asset_id)
        changed = rules.update(self.map_baseline(asset_id), current, values)
        self._change_maps({asset_id: changed})

    def _change_map_spawns(self, asset_id, operation):
        from . import map_spawns
        index_id, current, index = self.map_pair(asset_id)
        changed = operation(self.map_baseline(asset_id), current)
        if index is None:   # a download quest: no selection index
            from . import download_quests as dq
            maps.validate(dq.masked(self.map_baseline(asset_id), changed), changed, "map")
            self._change_maps({asset_id: changed})
            return
        maps.validate(self.map_baseline(asset_id), changed, "map")
        _, row = maps.check_pair(current, index)
        updated = bytearray(index)
        updated[row["grid"]:row["grid"]+256] = changed[maps.GRID:maps.GRID+256]
        maps.validate(self.map_baseline(index_id), bytes(updated), "index")
        self._change_maps({asset_id: changed, index_id: bytes(updated)})

    def move_map_spawn(self, asset_id, marker, target):
        from . import map_spawns
        self._change_map_spawns(asset_id, lambda stock, current: map_spawns.move(stock, current, marker, target))

    def restore_map_spawns(self, asset_id):
        from . import map_spawns
        self._change_map_spawns(asset_id, map_spawns.restore)

    def restore_map_rules(self, asset_id):
        from . import battle_rules as rules
        _, current, _ = self.map_pair(asset_id)
        stock = self.map_baseline(asset_id)
        changed = bytearray(current)
        changed[rules.OFFSET:rules.OFFSET+rules.SIZE] = stock[rules.OFFSET:rules.OFFSET+rules.SIZE]
        self._change_maps({asset_id: bytes(changed)})

    def edit_map_opponent(self, asset_id, index, *, cards=None, ai_index=None, sc=None, name=None):
        from . import opponents
        _, current, _ = self.map_pair(asset_id)
        lang=opponents.name_language(self.report,self.download_map(asset_id) or maps.kind(self.report['assets'][asset_id])[1])
        changed = opponents.update(self.map_baseline(asset_id), current, index, cards=cards, ai_index=ai_index, sc=sc, name=name, lang=lang)
        self._change_maps({asset_id: changed})

    def edit_map_spot(self, asset_id, x, y, code):
        """Place (code) or clear (0) a start/random spot in the placement grid (map_starts.py)."""
        from . import map_starts
        _, current, _ = self.map_pair(asset_id)
        self._change_maps({asset_id: map_starts.update(self.map_baseline(asset_id), current, x, y, code)})

    def move_map_spot(self, asset_id, code, source, target):
        from . import map_starts
        _, current, _ = self.map_pair(asset_id)
        self._change_maps({asset_id: map_starts.move(self.map_baseline(asset_id), current, code, source, target)})

    def restore_map_spots(self, asset_id):
        from . import map_starts
        _, current, _ = self.map_pair(asset_id)
        stock = self.map_baseline(asset_id)
        at = map_starts.PLACEMENT
        self._change_maps({asset_id: current[:at] + stock[at:at+256] + current[at+256:]})

    def edit_map_ai(self, asset_id, group, changes):
        from . import map_ai
        _, current, _ = self.map_pair(asset_id)
        self._change_maps({asset_id: map_ai.update(self.map_baseline(asset_id), current, group, changes)})

    def restore_map_ai(self, asset_id, group, ident=None):
        from . import map_ai
        _, current, _ = self.map_pair(asset_id)
        stock = self.map_baseline(asset_id)
        if ident is None:
            changed = map_ai.restore(stock, current, group)
        else:
            changed = map_ai.update(stock, current, group, {ident: map_ai.table(stock, group)["weights"][ident]})
        self._change_maps({asset_id: changed})

    def restore_map_opponent(self, asset_id, index):
        from . import opponents
        _, current, _ = self.map_pair(asset_id)
        stock = self.map_baseline(asset_id)
        opponents.slot(stock, index)
        changed = bytearray(current)
        at, word = opponents.DECK+index*opponents.STRIDE+24, opponents.AI+index*4
        start=opponents.DECK+index*opponents.STRIDE
        changed[start:start+opponents.NAME_SIZE]=stock[start:start+opponents.NAME_SIZE]
        changed[at:at+62] = stock[at:at+62]
        changed[word:word+4] = stock[word:word+4]
        self._change_maps({asset_id: bytes(changed)})

    def map_language(self, asset_id):
        """The language of a battle map file (a disc map definition or a download quest)."""
        lang = self.download_map(asset_id)
        if lang is not None:
            return lang
        spec = maps.kind(self.report["assets"][asset_id])
        if not spec or spec[0] != "map":
            raise FormatError("Select a battle map (CardBattleMap/m<number>p_<language>.bin) or a download quest")
        return spec[1]

    def edit_map_dialogue(self, asset_id, changes):
        """A battle map's CPU dialogue and messages (map_dialogue.update; this language file only)."""
        from . import map_dialogue
        lang = self.map_language(asset_id)
        _, current, _ = self.map_pair(asset_id)
        self._change_maps({asset_id: map_dialogue.update(current, changes, lang)})

    def edit_map_rewards(self, asset_id, **changes):
        """A battle map's reward cards, level overrides and unavailable Story Characters (map_rewards.update): a
        download quest's every language file follows; a disc map changes in this language file only."""
        self.map_language(asset_id)
        from . import map_rewards
        _, current, _ = self.map_pair(asset_id)
        self._change_maps({asset_id: map_rewards.update(current, **changes)})

    def restore_map(self, asset_id):
        if self.download_map(asset_id) is not None:   # back to the map as made (texts and dialogue too)
            self._change_maps({asset_id: self.map_baseline(asset_id)})
            return
        spec = maps.kind(self.report["assets"][asset_id])
        if not spec:
            raise FormatError("Select a battle map/index")
        if spec[0] == "index":
            self.map_baseline(asset_id)
            changes = {k: v for k, v in self.edits.items() if not maps.kind(self.report["assets"][int(k)])
                       or maps.kind(self.report["assets"][int(k)])[1] != spec[1]}
            if changes != self.edits:
                self.change(changes)
            return
        index_id, current, index = self.map_pair(asset_id)
        stock = self.map_baseline(asset_id)
        _, row = maps.check_pair(current, index)
        changed_index = bytearray(index)
        changed_index[row["grid"]:row["grid"]+256] = stock[maps.GRID:maps.GRID+256]
        self._change_maps({asset_id: stock, index_id: bytes(changed_index)})

    def validate_map_links(self):
        for key in self.edits:
            asset_id = int(key)
            spec = maps.kind(self.report["assets"][asset_id])
            if not spec:
                continue
            if spec[0] == "map":
                self.map_pair(asset_id)
            else:
                stock, current = self.map_baseline(asset_id), self.map_bytes(asset_id)
                for number, row in maps.index_info(stock).items():
                    at = row["grid"]
                    if stock[at:at+256] != current[at:at+256]:
                        map_id = self.map_asset(f"CardBattleMap/m{number:06d}p_{spec[1]}.bin")
                        self.map_pair(map_id)

    def edit_card_effect(self, asset_id, card_id, slot_index, *, template=None, expression=None):
        from .cards import update_effect
        stock, current = self.card_baseline(asset_id), self.card_bytes(asset_id)
        updated = update_effect(current, card_id, slot_index, stock=stock, template=template, expression=expression)
        self._change_card(asset_id, stock, current, updated)

    def restore_card_effect(self, asset_id, card_id, slot_index):
        from .cards import records, STRIDE, EFFECT_START, EFFECT_SIZE
        if type(slot_index) is not int or not 0 <= slot_index < 3:
            raise FormatError("Select ability slot 1–3")
        stock, current = self.card_baseline(asset_id), self.card_bytes(asset_id)
        index = next((i for i, row in enumerate(records(stock)) if int.from_bytes(row[:4], "big") == card_id), None)
        if index is None:
            raise FormatError("Unknown card ID")
        start = index*STRIDE + EFFECT_START + slot_index*EFFECT_SIZE
        updated = current[:start] + stock[start:start+EFFECT_SIZE] + current[start+EFFECT_SIZE:]
        self._change_card(asset_id, stock, current, updated)

    def restore_card(self, asset_id, card_id):
        from .cards import records, STRIDE
        stock = self.card_baseline(asset_id)
        index = next((i for i, row in enumerate(records(stock)) if int.from_bytes(row[:4], "big") == card_id), None)
        if index is None:
            raise FormatError("Unknown card ID")
        current = self.card_bytes(asset_id)
        updated = current[:index*STRIDE] + stock[index*STRIDE:(index+1)*STRIDE] + current[(index+1)*STRIDE:]
        edits = dict(self.edits)
        from .modpack_import import imported_base
        if updated == (imported_base(self, asset_id) or stock):
            edits.pop(str(asset_id), None)
        else:
            edits[str(asset_id)] = self.store(updated)
        self.change(edits)

    def asset_bytes(self, asset_id):
        from .formats import children
        asset = self.report["assets"][asset_id]
        if asset.get("clone_root") == asset_id:
            return self.clone_bytes(asset_id)
        if self.scene_file(asset):
            from .scene_import import Reader
            return Reader(self.report,self).read(asset_id)
        from . import particle_tables
        if particle_tables.is_asset(asset):
            return self.particle_bytes(asset_id)
        if maps.kind(asset):
            return self.parent_bytes(asset_id)[1]
        if asset["kind"] == "GVM texture bank":
            self.bank_asset(asset_id)
            return self.bank_bytes(asset_id)
        if palettes.is_asset(asset):
            return self.bank_bytes(asset_id)
        if asset["kind"] == "GX texture/palette":
            bank, index = self.texture_target(asset_id)
            return list(children("bank.gvm", self.bank_bytes(bank)))[index][2]
        if asset["kind"] == "Card definitions" and asset["depth"] > 0:
            return self.card_bytes(asset_id)
        if asset["kind"] == "Card text":
            return self.text_bytes(asset_id)
        if is_ai_asset(asset):
            return self.ai_bytes(asset_id)
        for key in self.edits:
            bank = self.report["assets"][int(key)]
            if self.root_id(bank) == asset_id:
                if any(s["op"] not in ("file", "prs", "encrypted_prs", "pae", "slice") for s in bank["locator"]):
                    return self.object(self.state["stock"][str(asset_id)])
                return self.parent_bytes(int(key))[1]
        return resolve(self.report, asset_id)

    def change(self, changes, *, removing=()):
        # A new scene's files stay in the project until new_scenes.remove names them (or Undo): an edit that returns
        # one to its template ("restore", equal to stock) keeps the template's content instead of dropping the file.
        for key in self.edits:
            if key not in changes and key not in removing and self.template_of(int(key)) is not None:
                changes = dict(changes);changes[key] = self.store(self.baseline(int(key)))
        if changes == self.edits:
            return
        history = self.state["history"][:self.state["cursor"] + 1]
        if len(history) >= 10000:
            raise FormatError("History limit reached; create a fresh project before further edits")
        history.append(changes)
        self.state["history"] = history
        self.state["cursor"] += 1

    def import_texture(self, asset_id, png):
        bank_id, index = self.texture_target(asset_id)
        # Snapshot the entire original parent before reading/importing an edit.
        self.baseline(bank_id)
        current = self.bank_bytes(bank_id)
        updated = palettes.import_png(current, png) if palettes.is_asset(self.report['assets'][bank_id]) else import_png(current, index, png)
        if updated == current:
            return
        changes = dict(self.edits)
        if palettes.is_asset(self.report['assets'][bank_id]) and updated == self.baseline(bank_id):
            changes.pop(str(bank_id), None)
        else:
            changes[str(bank_id)] = self.store(updated)
        self.change(changes)

    def revert(self, asset_id):
        asset = self.report["assets"][asset_id]
        if asset.get("clone_root") == asset_id:   # a custom character's BML: every member back to the template's
            changes = dict(self.edits)
            for member in self.clone_members(asset_id):
                changes.pop(str(member), None)
            self.change(changes)
            return
        if maps.kind(asset):
            self.restore_map(asset_id)
            return
        if asset["kind"] == "Card definitions":
            bank_id = asset_id if asset["depth"] > 0 else next(
                a["id"] for a in self.report["assets"] if a["parent"] == asset_id and a["kind"] == "Card definitions")
        elif musyx.kind(asset) or text_archive.kind(asset):
            changes = dict(self.edits)
            for ident in (self.sound_pair(asset_id) if musyx.kind(asset) else self.ui_text_pair(asset_id)):
                changes.pop(str(ident), None)
            self.change(changes)
            return
        elif asset["kind"] in ("GVM texture bank", "Card text") or dice_text.kind(asset) or shop_text.kind(asset) or is_ai_asset(asset) or adx.is_asset(asset) or self.model_file(asset) or self.scene_file(asset) or music_catalog.is_episode(asset):
            bank_id = asset_id
        else:
            bank_id = self.texture_target(asset_id)[0]
        from .modpack_import import restore_base
        if restore_base(self, bank_id):return
        changes = dict(self.edits)
        changes.pop(str(bank_id), None)
        self.change(changes)

    @property
    def can_undo(self):
        return self.state["cursor"] > 0

    @property
    def can_redo(self):
        return self.state["cursor"] < len(self.state["history"])-1

    def asset_modified(self, asset_id):
        """Whether Restore Asset would change anything for this catalog row."""
        asset = self.report["assets"][asset_id]
        root = asset.get("clone_root")
        if root is not None:   # a custom character: its BML's own entry is the copy and never counts as a change
            if root == asset_id:
                return any(str(i) in self.edits for i in self.clone_members(asset_id))
            return str(asset_id) in self.edits or (asset["parent"] != root and str(asset["parent"]) in self.edits)
        from .modpack_import import imported_base
        if asset['kind'] in ('Card definitions', 'Card text'):
            ident = asset_id
            if asset['kind'] == 'Card definitions' and asset['depth'] == 0:
                ident = next((a['id'] for a in self.report['assets'][asset_id:asset_id+64] if a['parent'] == asset_id and a['kind'] == 'Card definitions'), asset_id)
            imported = imported_base(self, ident)
            if imported is not None:
                stock = self.card_baseline(ident) if asset['kind'] == 'Card definitions' else self.text_baseline(ident)
                if imported != stock:return True
        if musyx.kind(asset):
            return any(str(i) in self.edits for i in self.sound_pair(asset_id))
        if text_archive.kind(asset):
            return any(str(i) in self.edits for i in self.ui_text_pair(asset_id))
        if str(asset_id) in self.edits or str(asset["parent"]) in self.edits:
            return True
        if asset["kind"] == "Card definitions" and asset["depth"] == 0:
            return any(a["parent"] == asset_id and str(a["id"]) in self.edits for a in self.report["assets"][asset_id:asset_id+64])
        return False

    def undo(self):
        self.state["cursor"] = max(0, self.state["cursor"] - 1)

    def redo(self):
        self.state["cursor"] = min(len(self.state["history"]) - 1, self.state["cursor"] + 1)

    # ---- File > Clear Undo History ----
    # Every Undo step keeps the files of its edits in objects/ (content-addressed), so a project grows with each
    # version of an edited texture or model. Clearing keeps the current state as the only step (no Undo, no Redo),
    # saves it, then deletes the objects nothing refers to any more. Referenced: the stock snapshots, the current
    # edits, digests anywhere else in the manifest (new_files and the like), and digests written inside a kept object
    # (the project's JSON files list other objects: story_chars 'files', imported pack 'chunks', figure_skins ...),
    # followed until nothing new is found. Every kept object is scanned as bytes, whatever its format.

    _DIGEST = re.compile(rb"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")

    def referenced_objects(self, state=None):
        """The object digests a project state needs (see above): only those present in objects/."""
        state = self.state if state is None else state
        folder = self.root / "objects"
        present = {p.name for p in folder.iterdir() if p.is_file() and re.fullmatch("[0-9a-f]{64}", p.name)}
        rest = {k: v for k, v in state.items() if k != "history"}
        current = state["history"][state["cursor"]]
        seeds = set(self._DIGEST.findall(json.dumps([rest, current]).encode("ascii")))
        found, queue = set(), [d.decode("ascii") for d in seeds]
        while queue:
            digest = queue.pop()
            if digest in found or digest not in present:
                continue
            found.add(digest)
            data = (folder / digest).read_bytes()
            queue += [d.decode("ascii") for d in self._DIGEST.findall(data)]
        return found

    def history_objects(self):
        """(count, bytes) of the objects that Clear Undo History would delete."""
        keep = self.referenced_objects(dict(self.state, history=[self.edits], cursor=0))
        drop = [p for p in (self.root / "objects").iterdir() if p.is_file() and re.fullmatch("[0-9a-f]{64}", p.name) and p.name not in keep]
        return len(drop), sum(p.stat().st_size for p in drop)

    def clear_history(self):
        """Keep the current state as the only history step, save the project (unsaved edits included), and delete the
        objects only older or newer steps used. Cannot be undone. Returns (objects deleted, bytes freed)."""
        self.state["history"] = [copy.deepcopy(self.edits)]
        self.state["cursor"] = 0
        self.save()   # the manifest no longer names the old steps before any of their files goes
        keep = self.referenced_objects()
        if not set(self.edits.values()) <= keep or not set(self.state["stock"].values()) <= keep:
            raise FormatError("A file of the current project is missing from its objects folder; nothing was deleted")
        count = freed = 0
        for path in (self.root / "objects").iterdir():
            if path.is_file() and re.fullmatch("[0-9a-f]{64}", path.name) and path.name not in keep:
                size = path.stat().st_size
                try:
                    path.unlink()
                except OSError:
                    continue   # (in use by another program: it stays, unused)
                count += 1;freed += size
        return count, freed

    def grown_bank(self, asset_id):
        """A GVM bank with more entries than stock (scene_replacement), or fewer (another scene's sky textures moved in,
        scene_sky): only a whole native file can carry them, so it is never reduced to a content-hash PNG pack."""
        asset = self.report["assets"][asset_id]
        if asset["kind"] != "GVM texture bank" or str(asset_id) not in self.edits:
            return False
        edited, stock = self.bank_bytes(asset_id), self.bank_bytes(asset_id, stock=True)
        return edited[:4] == b"GVMH" and int.from_bytes(edited[10:12], "big") != int.from_bytes(stock[10:12], "big")

    def png_built(self, editable):
        """Edits a normal (non-native) build ships as content-hash PNG replacements rather than in a rebuilt file."""
        return (not palettes.is_asset(editable) and editable["kind"] not in ("Card definitions", "Card text") and not is_ai_asset(editable)
                and not maps.kind(editable) and not adx.is_asset(editable) and not musyx.kind(editable) and not text_archive.kind(editable) and not dice_text.kind(editable) and not shop_text.kind(editable)
                and not self.model_file(editable) and not self.scene_file(editable) and not music_catalog.is_episode(editable)
                and not particle_is_asset(editable) and not self.gsl_member_file(editable) and not self.pae_file(editable))

    def parent_bytes(self, bank_id, *, native_formats=True, skip_png=False):
        from . import bml_archive
        from .afs import layout, rebuild as rebuild_afs
        from .textures import native_bank
        asset = self.editable_asset(bank_id)
        if self.scene_file(asset):
            return bank_id,self.asset_bytes(bank_id)
        if adx.is_asset(asset) and not adx.is_area_track(asset):
            return bank_id, self.audio_bytes(bank_id)
        from . import particle_tables
        if particle_tables.is_asset(asset):
            return bank_id, self.particle_bytes(bank_id)
        if music_catalog.is_episode(asset):
            data = self.object(self.edits[str(bank_id)]) if str(bank_id) in self.edits else self.baseline(bank_id)
            return bank_id, music_catalog.validate_episode(data, asset["name"])
        if maps.kind(asset):
            self.map_bytes(bank_id)
            from . import opponents
            return bank_id, maps.pack(self.baseline(bank_id), self.map_bytes(bank_id), maps.kind(asset)[0], opponents.name_language(self.report,maps.kind(asset)[1]))
        if any(s["op"] not in ("file", "prs", "encrypted_prs", "pae", "slice", "bml") for s in asset["locator"]):
            raise FormatError("Native BML/AFS variant is unsupported; build a PNG texture pack")
        root_id = self.root_id(asset)
        self.baseline(bank_id)
        original = self.object(self.state["stock"][str(self.stock_root(asset))])
        branches = []
        ids = {bank_id} | {int(k) for k in self.edits if self.root_id(self.editable_asset(int(k))) == root_id
                           and not (skip_png and self.png_built(self.editable_asset(int(k))) and not self.grown_bank(int(k)))}
        if asset.get("clone_root") is not None:
            ids.discard(root_id)   # a custom character: its BML's own entry is the copy, not an edit of a member
            ids -= set(self.clone_appended(root_id))   # its motions from other files are appended by clone_bytes
        for current_id in sorted(ids):
            current = self.editable_asset(current_id)
            if any(s["op"] not in ("file", "prs", "encrypted_prs", "pae", "slice", "bml") for s in current["locator"]):
                raise FormatError("Native BML/AFS variant is unsupported; build a PNG texture pack")
            stock = self.baseline(current_id)
            if current["kind"] == "Card definitions":
                payload = self.card_bytes(current_id)
            elif current["kind"] == "Card text":
                payload = self.text_bytes(current_id)
            elif is_ai_asset(current):
                payload = self.ai_bytes(current_id)
            elif adx.is_area_track(current):   # an Episode I&II area-music track: its AFS bank is rebuilt around it
                payload = self.audio_bytes(current_id)
            elif musyx.kind(current) or text_archive.kind(current) or dice_text.kind(current) or shop_text.kind(current):
                payload = self.object(self.edits[str(current_id)])
            elif self.loose_texture(current):
                raise FormatError("Native export of loose AFS textures (character archives) is not supported; build a PNG pack")
            elif palettes.is_asset(current):
                payload = self.bank_bytes(current_id)
            elif self.model_file(current) or self.gsl_member_file(current) or self.pae_file(current):
                payload = self.object(self.edits[str(current_id)])
            else:
                edited = self.bank_bytes(current_id)
                if current.get("clone_root") is not None and native_formats and not self.grown_bank(current_id):
                    # A custom character's textures always travel inside its own BML (a content-matched PNG would
                    # repaint the template too). Where the stock texture format cannot be written back, the bank
                    # keeps the imported picture's own format (RGBA8), which the game reads as well.
                    try:
                        payload = native_bank(stock, edited)
                    except FormatError:
                        payload = edited
                else:
                    payload = edited if self.grown_bank(current_id) or not native_formats else native_bank(stock, edited)
            branches.append((current["locator"][1:], payload))

        # An AE package edited as a whole file (its animation: pae_anim) and textures of its GVM edited too: the
        # textures are written into the edited file (the GVM has the same place and size in both).
        pae_root = self.pae_file(self.report["assets"][root_id]) and len(branches) > 1

        def visit(raw, nodes):
            leaves = [payload for path, payload in nodes if not path]
            if pae_root and raw is original and len(leaves) == 1 and len(nodes) > 1:
                raw, nodes, leaves = leaves[0], [(path, payload) for path, payload in nodes if path], []
            if leaves:
                if len(leaves) != len(nodes) or any(p != leaves[0] for p in leaves):
                    raise FormatError("Conflicting parent/child edits")
                return leaves[0]
            groups = {}
            for path, payload in nodes:
                key = json.dumps(path[0], sort_keys=True)
                groups.setdefault(key, (path[0], []))[1].append((path[1:], payload))
            if all(step["op"] == "bml" for step, _ in groups.values()):
                # Members of one BML archive: rebuilt once, every changed member by its entry and part.
                changes = {}
                for step, children in groups.values():
                    stock = self.unwrap(raw, step)
                    changes[(step["ordinal"], step["part"])] = visit(stock, children)
                result = bml_archive.rebuild(raw, changes)
                bml_archive.verify(raw, result, changes)
                return result
            if all(step.get("container") == "gsl" for step, _ in groups.values()):
                # Members of one GSL archive (Episode I&II): rebuilt once in table order (gsl.rebuild).
                members, changes = {m["ordinal"]: m for m in gsl_archive.layout(raw)}, {}
                for step, children in groups.values():
                    stock = members.get(step["ordinal"])
                    if step["op"] != "slice" or stock is None or (stock["offset"], stock["size"]) != (step["offset"], step["size"]):
                        raise FormatError("GSL stock locator does not match its member")
                    changes[step["ordinal"]] = visit(raw[stock["offset"]:stock["offset"] + stock["size"]], children)
                result = gsl_archive.rebuild(raw, changes)
                gsl_archive.verify(raw, result, changes)
                return result
            if raw.startswith(b"AFS\0"):
                spec, changes = layout(raw), {}
                for step, children in groups.values():
                    index = step.get("ordinal")
                    if step["op"] != "slice" or type(index) is not int or not 0 <= index < len(spec.entries):
                        raise FormatError("Unsupported AFS child locator")
                    offset, size = spec.entries[index]
                    if (offset, size) != (step["offset"], step["size"]):
                        raise FormatError("AFS stock locator does not match ordinal")
                    changes[index] = visit(raw[offset:offset+size], children)
                return rebuild_afs(raw, changes)
            if len(groups) != 1:
                raise FormatError("Multiple edits require a supported shared container")
            step, children = next(iter(groups.values()))
            if step["op"] not in ("prs", "encrypted_prs", "pae"):
                raise FormatError("Native BML/AFS variant is unsupported; build a PNG texture pack")
            return self.wrap(raw, step, visit(self.unwrap(raw, step), children))

        result = visit(original, branches)
        for path, expected in branches:
            if pae_root and not path:   # the edited package: the same animation and texture table, its textures edited
                from . import pae_anim
                mine, built = pae_anim.unpack(expected), pae_anim.unpack(result)
                if (mine["anim"], mine["table"]) != (built["anim"], built["table"]):
                    raise FormatError("Rebuilt parent validation failed")
                continue
            check = result
            for step in path:
                # Changed AFS offsets are resolved by stable member ordinal.
                if step["op"] == "slice" and step.get("container") == "gsl":
                    check = gsl_archive.member(check, step["ordinal"])
                elif step["op"] == "slice" and check.startswith(b"AFS\0"):
                    offset, size = layout(check).entries[step["ordinal"]]
                    check = check[offset:offset+size]
                elif step["op"] == "bml":
                    check = bml_archive.member(check, step["ordinal"], step["part"])
                else:
                    check = self.unwrap(check, step)
            if check != expected:
                raise FormatError("Rebuilt parent validation failed")
        return root_id, result

    @staticmethod
    def wrap(raw, step, updated):
        from prs_encode import compress
        if step["op"] == "prs":
            start = step["start"]
            if start not in (0, 4):
                raise FormatError("Unknown PRS framing")
            _, end = prs_decode(raw, start)
            return (len(updated).to_bytes(4, "big") if start else b"") + compress(updated) + raw[end:]
        if step["op"] == "pae":
            # A size-preserving GVM cannot move animation or texture-table
            # pointers. Keep the complete header, prefix, decoder suffix and
            # stored trailer. Unknown flag variants remain read-only.
            import struct
            flags = int.from_bytes(raw[2:4], "big")
            size = int.from_bytes(raw[4:8], "big")
            ao, az, to, tz, go = struct.unpack_from(">5I", raw, 12)
            if flags not in (0, 1) or max(ao + az, to + tz) > go or len(updated) != size - go:
                raise FormatError("Native PAE requires known flags, disjoint prefix tables and an unchanged GVM size")
            if flags:
                body, end = prs_decode(raw, 32)
                body = body[:go] + updated + body[size:]
                updated = raw[:32] + compress(body) + raw[end:]
            else:
                updated = raw[:32+go] + updated + raw[32+size:]
            return updated
        if step["op"] == "encrypted_prs":
            from psocrypt import V2
            seed = raw[4:8]
            decrypted = V2(int.from_bytes(seed, "big")).crypt(raw[8:])
            _, end = prs_decode(decrypted)
            return len(updated).to_bytes(4, "big") + seed + V2(int.from_bytes(seed, "big")).crypt(compress(updated) + decrypted[end:])
        raise FormatError("Unsupported native wrapper")

    def build(self, destination, *, experimental_native=False, progress=None):
        """Write the modpack ZIP; returns the manifest. progress(fraction 0-1, message) is called between steps (from
        the calling thread; build_window runs this in a worker); it may raise to cancel (no file is left behind)."""
        def step(fraction, message):
            if progress is not None:
                progress(fraction, message)
        step(0.0, "Checking the project…")
        from . import game_profiles
        # Episode I&II projects build the same ZIP and mod.txt (with game=ep12 / ep12plus): their changed disc files,
        # every identical copy in the area GSL archives included, and texture edits as texturepack PNGs (ep12_files).
        ep12 = game_profiles.is_ep12(self.report)
        if self.dirty:
            raise FormatError("Save the project before building")
        target = Path(destination).resolve()
        if target == Path(self.report["source"]).resolve() or target == self.path or target.is_relative_to(self.root / "objects"):
            raise FormatError("Build destination cannot replace source/project/objects")
        if target.is_dir():
            raise FormatError("The build destination is a folder; choose a ZIP file name")
        # An existing ZIP of that name (an older build) is replaced once the new one is complete and checked.
        if not ep12:
            self.validate_map_links()
        from . import new_scenes
        new_scenes.check(self)   # a map moved onto stage 10/16 needs its new scene
        from . import new_lobbies
        new_lobbies.check(self)   # every listed lobby has its scene
        from . import new_cities
        new_cities.check(self)   # every city scene a chapter uses has its render REL
        from . import music_list
        music_list.check(self)   # every track caelum_music.txt names exists
        from . import com_decks
        com_decks.check(self)    # every deck of caelum_com_decks.txt still fits the cards and Story Characters
        from . import sc_weapons
        sc_weapons.check(self)   # every line of caelum_sc_weapons.txt names a Story Character and a weapon item card
        meta = self.state["metadata"]
        self.metadata(meta["name"], meta["author"], meta["version"], meta["region"], meta.get("website", ""), meta.get("pack_region", ""),
                      meta.get("server_keys", ""))
        pack_region = meta.get("pack_region") or meta["region"]
        # Pack Settings > Auto-increment version: each successful build ships version + 0.1 and keeps it in the project's
        # settings; a version the user typed since the last build (version_edited) is built as typed.
        version = meta["version"].strip()
        if meta.get("auto_version") and not meta.get("version_edited"):
            version = self.next_version(version)
        # Server modpack (Pack Settings > Server keys): <name>_server.zip is written beside the plain ZIP, which stays
        # for Test in Caelum; older files of those names are replaced.
        from . import server_pack
        servers = server_pack.parse_server_keys(meta.get("server_keys", ""))
        server_target = target.with_name(target.stem + "_server.zip") if servers else None
        if server_target is not None and server_target.is_dir():
            raise FormatError(f"{server_target.name} is a folder; choose another ZIP file name")
        self.last_server_pack = None
        outputs = {}
        manifest = []
        built_roots = set()
        self.last_build_notes = []
        if ep12:
            from . import ep12_files
            outputs, manifest, self.last_build_notes = ep12_files.pack_outputs(
                self, progress=lambda fraction, message: step(0.05 + 0.75 * fraction, message))
        disc_names = {ascii_fold(PurePosixPath(a["name"]).name) for a in self.report["assets"][:self.disc_count] if a["depth"] == 0}
        edit_keys = [] if ep12 else list(self.edits)   # (Episode I&II: built above)
        for number, key in enumerate(edit_keys):
            bank_id = int(key)
            step(0.05 + 0.75 * number / max(1, len(edit_keys)),
                 f"Building {PurePosixPath(self.report['assets'][bank_id]['name']).name} ({number + 1} of {len(edit_keys)})…")
            if self.is_new_file(bank_id):
                asset = self.report["assets"][bank_id]
                if asset["kind"] in ("New cards", "New scenes", "Download quest", "Scene culling settings", "Imported modpack content", "Story characters"):   # new_cards: built below; new_scenes: the project's list only;
                    continue                                                         # download quests: for the server (Export Download Quest)
                if asset.get("clone_root") not in (None, bank_id):
                    continue   # a custom character's member: packed inside its BML (clone_bytes)
                if pack_region != self.report["identity"]["region"] and self.added_file_region_specific(bank_id):
                    raise FormatError(f"This pack adds {asset['name']}, made from region-specific files, so it must target its "
                                      f"source region: set Region in Pack Settings to {self.report['identity']['region']} or leave it blank")
                base = PurePosixPath(asset["name"]).name;folded = ascii_fold(base)
                if folded in disc_names or folded in outputs:
                    raise FormatError(f"Added file {base} would replace another file of the same name")
                if asset.get("clone_root") == bank_id:
                    data = self.clone_bytes(bank_id)   # the template BML with this character's models, textures and motions
                elif (self.template_of(bank_id) is not None and not (self.scene_file(asset) or asset["kind"] == "GVM texture bank")
                        or asset["kind"] in ("New lobbies", "New cities", "Music list", "COM decks", "Game rules", "Story Character weapons", "Lobby lighting")):
                    data = self.object(self.edits[key])   # a new scene's sky model / motion / data file, caelum_lobbies.txt: as is
                else:
                    data = self.asset_bytes(bank_id)
                outputs[folded] = (base, data)
                manifest.append({"path": asset["name"], "entry": base, "added": True, "sha256": sha(data), "bytes": len(data)})
                continue
            if self.report["assets"][bank_id]["kind"] in ("Card definitions", "Card text"):
                continue   # card stats and card text: as additions in caelum_cards.bin (card_merge.py, below), any region
            from . import card_art
            if card_art.is_archive(self.report["assets"][bank_id]):   # card art -> texture-pack PNGs (content-matched)
                share = 0.75 / max(1, len(edit_keys))   # this edit's slice of the bar, split per picture
                start = 0.05 + 0.75 * number / max(1, len(edit_keys))
                pictures = lambda done, total, label: step(start + share * done / max(1, total),
                                                           f"Building card art: {label} ({done + 1} of {total})…")
                for name, data, member in card_art.pack_outputs(self, pictures):   # texture-pack PNGs / caelum_cardtex member files
                    if name in outputs and outputs[name][1] != data:
                        raise FormatError(f"Card art member {member} would replace {name}, which another edit also writes")
                    outputs[name] = (name, data)
                    manifest.append({"archive": card_art.ARCHIVE, "member": member, "entry": name, "sha256": sha(data), "bytes": len(data)})
                continue
            editable = self.editable_asset(bank_id)
            root_file = self.report["assets"][self.root_id(editable)]
            if pack_region != self.report["identity"]["region"] and region_specific(root_file["name"]) and not (
                    self.png_built(editable) and not experimental_native and not self.grown_bank(bank_id)):
                # PNG texture replacements match textures by content, so they never apply to another region's file
                raise FormatError(f"This pack changes {root_file['name']}, which differs between the PAL, USA and Japan discs, "
                                  f"so it must target its source region: set Region in Pack Settings to "
                                  f"{self.report['identity']['region']} or leave it blank")
            if not experimental_native and self.png_built(editable) and not self.grown_bank(bank_id):
                import io
                from .textures import image, replacement_name
                asset = self.editable_asset(bank_id) if self.loose_texture(editable) else self.bank_asset(bank_id)
                stock = self.bank_bytes(bank_id, stock=True)
                updated = self.bank_bytes(bank_id)
                from .formats import children
                for index, _ in enumerate(children("stock.gvm", stock)):
                    original_image = image(stock, index)
                    changed_image = image(updated, index)
                    if original_image.tobytes() == changed_image.tobytes():
                        continue
                    name = "texturepack/" + replacement_name(stock, index)
                    output = io.BytesIO()
                    changed_image.save(output, format="PNG")
                    data = output.getvalue()
                    if name in outputs and outputs[name][1] != data:
                        raise FormatError("Identical source texture content has conflicting edits; unify the replacements")
                    outputs[name] = (name, data)
                    manifest.append({"bank": asset["name"], "texture": index, "entry": name,
                                     "stock_sha256": asset["sha256"], "sha256": sha(data), "bytes": len(data)})
                continue
            root_id = self.root_id(editable)
            if root_id in built_roots:
                continue
            # A PNG-built texture sharing this file (a BML's GVM next to an edited model) stays in the PNG pack.
            root_id, data = self.parent_bytes(bank_id, native_formats=True, skip_png=not experimental_native)
            built_roots.add(root_id)
            asset = self.report["assets"][root_id]
            base = PurePosixPath(asset["name"]).name
            folded = ascii_fold(base)
            if folded in self.report["basename_collisions"]:
                raise FormatError(f"Ambiguous runtime basename {base}; this profile has multiple source files with that name")
            if folded in outputs:
                raise FormatError("Multiple edits target one parent; unsupported parent graph")
            if base.lower() == "mod.txt" or len(data) > 256 << 20:
                raise FormatError("Invalid override name/size")
            outputs[folded] = (base, data)
            manifest.append({"path": asset["name"], "entry": base, "stock_sha256": asset["sha256"], "sha256": sha(data), "bytes": len(data)})
        from . import new_cards, modpack_import
        retained = {} if ep12 else modpack_import.pack_outputs(self)
        # An imported pack's card table and TextCard files are the project's card base now (imported_base), so
        # card_merge.py ships their changes in caelum_cards.bin; the whole files would bind the pack to one region.
        retained = {k: v for k, v in retained.items() if not (k == "psocarddatatbl_base.prs" or k.startswith("textcard"))}
        retained.update(outputs)  # later native edits replace finished imported files
        outputs = retained
        for folded, (base, data) in outputs.items():
            if not any(m.get("entry") == base for m in manifest):
                manifest.append({"path": base, "entry": base, "imported": True, "sha256": sha(data), "bytes": len(data)})
        step(0.8, "Adding the new cards…")
        for folded, (base, data) in ({} if ep12 else new_cards.pack_outputs(self, pack_region == self.report["identity"]["region"])).items():
            if folded in modpack_import.RULES and folded in outputs:
                data = modpack_import.combine_rules(outputs[folded][1], data, sounds=folded == 'caelum_card_sound.txt')
            outputs[folded] = (base, data)
            manifest = [m for m in manifest if m.get("entry") != base]
            manifest.append({"path": base, "entry": base, "new_cards": True, "sha256": sha(data), "bytes": len(data)})
        from . import card_merge
        for folded, (base, data) in ({} if ep12 else card_merge.pack_output(self)).items():   # new cards, card stats, card text
            if folded in outputs:
                raise FormatError(f"{base} is already in the pack (an imported pack's file): remove that import first")
            outputs[folded] = (base, data)
            manifest.append({"path": base, "entry": base, "card_merge": True, "sha256": sha(data), "bytes": len(data)})
        if not ep12:
            from . import scene_culling
            scene_culling.pack_outputs(self, outputs, manifest)
            from . import story_chars
            story_chars.pack_outputs(self, outputs, manifest)   # caelum_story_chars.txt + the Story Characters' single models
        self.last_build_online = sorted((PurePosixPath(name).name if not name.startswith("texturepack/") else name,
                                         online_cosmetic(name)) for name, _ in outputs.values())
        lines = [f"name={meta['name']}", f"author={meta['author']}", f"version={version}"]
        if meta.get("website"):
            lines.append(f"website={meta['website']}")
        lines.append(f"region={pack_region}")
        if ep12:   # (Caelum, an Episode III program, refuses a pack whose game is not ep3)
            from . import ep12_files
            lines.append(f"game={ep12_files.game_line(self.report)}")
        text = "\n".join(lines) + "\n"
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=target.parent, suffix=".zip.tmp")
        os.close(fd)
        try:
            from . import modpack_metadata
            step(0.83, "Saving editing information for future imports…")
            editing_info, editing_files = modpack_metadata.encode(self, outputs, manifest)
            entries = [("mod.txt", text.encode("utf-8")), (modpack_metadata.NAME, editing_info)] + editing_files + sorted(outputs.values())
            if len(entries) > 65535 or sum(len(data) for _, data in entries) > 4 << 30:
                raise FormatError("This pack exceeds the game’s file count or unpacked size limit. Split it into smaller packs.")
            with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, allowZip64=False) as archive:
                for number, (name, data) in enumerate(entries):
                    step(0.84 + 0.12 * number / len(entries), f"Writing the ZIP: {name} ({number + 1} of {len(entries)})…")
                    info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = 0o100644 << 16
                    archive.writestr(info, data)
            if Path(temporary).stat().st_size > 1 << 30:
                raise FormatError("Pack exceeds runtime ZIP size limit")
            step(0.97, "Checking the ZIP…")
            with zipfile.ZipFile(temporary) as archive:
                if archive.testzip():
                    raise FormatError("ZIP CRC validation failed")
            if server_target is not None:   # sealed from the checked ZIP, compared file by file before it is published
                step(0.98, "Sealing the server modpack…")
                pack_id, pack_key = server_pack.project_key(self.root)
                try:
                    server_pack.build(temporary, server_target, servers, pack_id, pack_key)
                except server_pack.ServerPackError as error:
                    raise FormatError(str(error))
                self.last_server_pack = {"zip": str(server_target), "sha256": sha(server_target.read_bytes()),
                                         "key_line": server_pack.key_line(pack_id, pack_key, meta["name"])}
            # Publish in one step: the finished, checked ZIP takes the name, replacing an older build of that name
            # (until then the old file is untouched; a failed or cancelled build leaves it as it was).
            replace_file(temporary, target)
            if meta["version"] != version or meta.get("version_edited"):   # saved at once: the project stays unchanged
                meta["version"] = version
                meta.pop("version_edited", None)
                self.save()
            atomic_json(self.root / "last-build.json", {"zip": str(target), "sha256": sha(target.read_bytes()), "metadata": meta,
                                                      "server_zip": self.last_server_pack["zip"] if self.last_server_pack else None,
                                                      "server_sha256": self.last_server_pack["sha256"] if self.last_server_pack else None,
                                                      "output_mode": "EXPERIMENTAL native parent" if experimental_native else
                                                          ("textures + native scene data" if any(self.scene_file(self.editable_asset(int(k))) for k in self.edits) else
                                                           "textures/data + audio" if any(adx.is_asset(self.editable_asset(int(k))) or musyx.kind(self.editable_asset(int(k))) for k in self.edits) else
                                                           "PNG textures + battle maps/data" if any(maps.kind(self.editable_asset(int(k))) for k in self.edits) else
                                                           "PNG textures + AI/card data/text" if any(is_ai_asset(self.editable_asset(int(k))) for k in self.edits) else
                                                           "PNG textures + card data/text" if any(self.editable_asset(int(k))["kind"] == "Card text" for k in self.edits) else
                                                           "PNG textures + common card data" if any(self.editable_asset(int(k))["kind"] == "Card definitions" for k in self.edits) else "content-hash PNG"),
                                                      "overrides": manifest})
        finally:
            Path(temporary).unlink(missing_ok=True)
        step(1.0, "Done")
        return manifest
