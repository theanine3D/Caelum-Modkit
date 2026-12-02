"""Named character recipes from the disc, built by the game's own ported routines.

For each stock appearance record (npcplayerchar.dat, gameshowchar.dat) the character bridge runs the player's ports of
PSO3_TChCrLoad_RequestModel, PSO3_ChrCreate_GetPartTextureSets / BuildPartTextureNames (z_character_parts.c) and the
proportion clamp / sector routines (z_character_morph.c) over the disc's own PsoV3.dol. The requests are then resolved
to files, texture ordinals and morph shapes (resolve_records) and cached beside the disc index. This replaces the
research chain check_character_parts.py -> check_character_morph.py -> audit_character_resources.py, which compares
the same ports with original PPC C and stays the evidence for them.

It also lists the field NPC object classes (FIELD_NPCS): single-piece NPCs from BML archives and model RELs, with the
textures each class binds. Quest scripts choose which of these appear where; that placement is not covered.
"""
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from . import afs, native
from .catalog import atomic_json, resolve
from .character_assembly import attachment_nodes, model_node_records
from .character_morph import RAM_BASE, RAM_SIZE, control_words, sector_shapes
from .formats import FormatError

VERSION = 8   # 8: story characters take their bm_cardplayer_*_parts.bml hair / cap / head (story_models)
APPEARANCE_TABLES = (("npcplayerchar.dat", 64), ("gameshowchar.dat", 4))
# Data addresses the routines use, per build: PAL from the ports; USA and Japan through the project's
# PAL -> NTSC / JPN data maps (region_maps/pal_to_ntsc_data.json, pal_to_jpn_data.json).
ADDRESSES = {
    "P": {"descriptors": 0x80462950, "texture_partitions": 0x804623E8, "morph_stride": 0x8045D2B8, "morph_start": 0x8045D304,
          "story_models": 0x804810A8},
    "E": {"descriptors": 0x80460598, "texture_partitions": 0x80460030, "morph_stride": 0x8045AF00, "morph_start": 0x8045AF4C,
          "story_models": 0x8047ECD0},
    "J": {"descriptors": 0x8045F9E0, "texture_partitions": 0x8045F478, "morph_stride": 0x8045A348, "morph_start": 0x8045A394,
          "story_models": 0x8047DF98},
}
PORT_DESCRIPTORS = ADDRESSES["P"]["descriptors"]   # CHR_TABLE in z_character_parts.c
DESCRIPTOR_STRIDE, DESCRIPTOR_COUNT = 0x2C, 19
RELOCATED = 0x81400000   # memory_image: strings moved out of the port's descriptor-table range (Episode I&II Plus)


def native_visual(raw):
    """Serialized visual records are little-endian in their numeric fields; the loader routines get native BE."""
    data = bytearray(raw)
    for offset, size in [(0x18, 4), (0x2C, 4), (0x34, 4)] + [(i, 2) for i in range(0x38, 0x48, 2)] + [(0x48, 4), (0x4C, 4)]:
        data[offset:offset + size] = raw[offset:offset + size][::-1]
    return bytes(data)


class GameDol:
    """The disc's PsoV3.dol: the game code (the boot DOL is only a loader)."""
    def __init__(self, data):
        self.data = data
        self.offsets = struct.unpack_from(">18I", data, 0)
        self.addresses = struct.unpack_from(">18I", data, 0x48)
        self.sizes = struct.unpack_from(">18I", data, 0x90)

    def a2f(self, address):
        for o, a, s in zip(self.offsets, self.addresses, self.sizes):
            if o and a <= address < a + s:
                return o + address - a
        raise FormatError("Address outside the game DOL: %08X" % address)

    def u32(self, address):
        return struct.unpack_from(">I", self.data, self.a2f(address))[0]

    def cstr(self, address):
        at = self.a2f(address)
        return self.data[at:self.data.index(b"\0", at)]

    def image(self):
        memory = bytearray(RAM_SIZE)
        for o, a, s in zip(self.offsets, self.addresses, self.sizes):
            if o:
                if a < RAM_BASE or a + s > RAM_BASE + RAM_SIZE:
                    raise FormatError("Game DOL section outside emulated memory")
                memory[a - RAM_BASE:a - RAM_BASE + s] = self.data[o:o + s]
        return memory


ADDRESS_KEYS = ("descriptors", "texture_partitions", "morph_stride", "morph_start", "story_models")


def table_addresses(region):
    """The table addresses of a build: the Episode III rows above ("P", "E", "J"), an Episode I&II build's
    game_profiles.json row (tables.character_tables, found by temp/ep12_phase7_1113/find_char_tables.py), or the tables
    located in an unverified Episode I&II build's DOL when it was opened (ep12_tables, key "dol:<sha256>")."""
    if region in ADDRESSES:
        return ADDRESSES[region]
    from . import game_profiles
    if region.startswith("dol:"):
        from . import ep12_tables
        found = ep12_tables.located(region[4:])
        if found and found.get("character_tables"):
            return {k: int(v, 16) for k, v in found["character_tables"].items() if k in ADDRESS_KEYS}
    for row in game_profiles.builds():
        tables = row.get("tables", {}).get("character_tables")
        if row["id"] == region and tables:
            return {k: int(v, 16) for k, v in tables.items() if k in ADDRESS_KEYS}
    raise FormatError("No character tables known for build " + region)


def region_of(report):
    """The key of the disc's table addresses (table_addresses)."""
    from . import game_profiles
    if game_profiles.is_ep12(report):
        identity = report["identity"]
        row = game_profiles.build_for(identity.get("disc_id"), identity.get("revision"), identity.get("dol_sha256"))
        if row and row.get("tables", {}).get("character_tables"):
            return row["id"]
        if game_profiles.has_tables(report, "character_tables"):   # an unverified build: tables located at open time
            return "dol:" + identity.get("dol_sha256", "")
        raise FormatError("Character recipes need this Episode I&II build's own game tables, and they were not found "
                          "in its executable.")
    code = report["identity"]["disc_id"][3:4]
    if code not in ADDRESSES:
        raise FormatError("No character tables known for disc region " + code)
    return code


def find_root(report, name):
    matches = [a for a in report["assets"] if a["depth"] == 0 and a["name"].casefold() == name.casefold()]
    if len(matches) != 1:
        raise FormatError("Missing or ambiguous disc file: " + name)
    return matches[0]


def descriptor_pointers(dol, table):
    """Pointers reachable from the descriptor table, as the parts routines follow them (for the overlap guard)."""
    reach = set()
    for e in range(DESCRIPTOR_COUNT):
        entry = table + e * DESCRIPTOR_STRIDE
        for field in (0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28):
            p = dol.u32(entry + field)
            if not p:
                continue
            reach.add(p)
            if field == 0x1C:
                continue
            lists = [p] if field == 0x28 else []
            for i in range(64):
                try:
                    q = dol.u32(p + i * 4)
                except FormatError:
                    break
                if not 0x80003000 <= q < 0x81800000:
                    break
                reach.add(q)
                if field in (0x20, 0x24):
                    lists.append(q)
            for at in lists:
                try:
                    names, count = dol.u32(at), dol.u32(at + 4)
                except FormatError:
                    continue
                if names and count <= 8:
                    reach.add(names)
                    reach.update(dol.u32(names + j * 4) for j in range(count))
    return reach


def memory_image(dol, region):
    """The DOL at its own addresses, with the descriptor table also at the address the PAL-built port reads."""
    memory = dol.image()
    table = table_addresses(region)["descriptors"]
    if table != PORT_DESCRIPTORS:
        span = DESCRIPTOR_COUNT * DESCRIPTOR_STRIDE
        overlap = sorted(p for p in descriptor_pointers(dol, table) if PORT_DESCRIPTORS <= p < PORT_DESCRIPTORS + span)
        if overlap:
            # Episode I&II Plus: texture name strings the table reaches lie where the port reads its table. Each is
            # moved to RELOCATED (emulated RAM the bridge leaves unused: it works at 0x81500000+, stack 0x817FF000)
            # and every data word pointing at it is repointed, so the copied table cannot overwrite them.
            data_ranges = [(a - RAM_BASE, a - RAM_BASE + s) for i, (o, a, s) in
                           enumerate(zip(dol.offsets, dol.addresses, dol.sizes)) if i >= 7 and o and s]
            at = RELOCATED
            for p in overlap:
                try:
                    text = dol.cstr(p)
                except (FormatError, ValueError):
                    text = None
                if not text or len(text) > 64 or not all(32 <= c < 127 for c in text):
                    raise FormatError("Character descriptor data overlaps the port's table address on this build")
                memory[at - RAM_BASE:at - RAM_BASE + len(text) + 1] = text + b"\0"
                old = struct.pack(">I", p)
                for low, high in data_ranges:
                    i = memory.find(old, low, high)
                    while i >= 0:
                        if i % 4 == 0:
                            memory[i:i + 4] = struct.pack(">I", at)
                        i = memory.find(old, i + 1, high)
                at += (len(text) + 4) & ~3
        start = table - RAM_BASE
        memory[PORT_DESCRIPTORS - RAM_BASE:PORT_DESCRIPTORS - RAM_BASE + span] = memory[start:start + span]
    return memory


def appearances(report):
    rows = []
    for name, expected in APPEARANCE_TABLES:
        asset = find_root(report, name)
        raw = resolve(report, asset["id"])
        if len(raw) != expected * 80:
            raise FormatError("Unsupported appearance record count in " + name)
        for i in range(expected):
            record = raw[i * 80:(i + 1) * 80]
            rows.append({"disc": report["identity"]["disc_id"], "table": name, "index": i,
                         "name": record[:16].split(b"\0")[0].decode("shift_jis", "replace"), "raw": record})
    return rows


def run_bridge(memory, visuals, bridge=None):
    bridge = Path(bridge) if bridge else native.bridge_path("character_bridge")
    if not bridge.is_file():
        raise FormatError("The character helper is not built; run the Modkit build script")
    words = control_words()
    job = b"CRECIPE1" + struct.pack(">2I", len(visuals), len(words))
    job += b"".join(struct.pack(">2I", a, v) for a, v in words) + b"".join(visuals) + bytes(memory)
    with tempfile.TemporaryDirectory(prefix="caelum_characters_") as folder:
        source, output = Path(folder) / "job.bin", Path(folder) / "recipes.tsv"
        source.write_bytes(job)
        run = subprocess.run([str(bridge.resolve()), str(source), str(output)], capture_output=True, timeout=120,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if run.returncode:
            raise FormatError("Character helper failed: " + run.stderr.decode("utf-8", "replace")[-500:])
        return output.read_text(encoding="latin-1")


def native_recipes(report, dol, bridge=None):
    """Base parts, texture names and morph weights per appearance, from the ported routines."""
    rows = appearances(report)
    memory = memory_image(dol, region_of(report))
    text = run_bridge(memory, [native_visual(r["raw"]) for r in rows], bridge)
    recipes = [dict({k: v for k, v in r.items() if k != "raw"}, models={}, textures={}) for r in rows]
    morphs = []
    for line in text.splitlines():
        kind, index, *rest = line.split("\t")
        row = recipes[int(index)]
        if kind == "M":
            row["models"][{"64": "body", "32": "head", "16": "hair", "8": "cap"}[rest[0]]] = rest[1]
        elif kind == "T":
            row["textures"].setdefault({"0": "accessory", "1": "head", "2": "body"}[rest[0]], []).append(rest[1])
        elif kind == "W":
            sector = int(rest[0])
            shapes = sector_shapes(sector)
            visual = native_visual(rows[int(index)]["raw"])
            morphs.append({"disc": row["disc"], "table": row["table"], "index": row["index"],
                           "visual_sha256": hashlib.sha256(visual).hexdigest(), "sector": sector,
                           "load_order": sorted(shapes),
                           "blend": [{"shape": shape, "weight_bits": bits,
                                      "weight": struct.unpack(">f", bytes.fromhex(bits))[0]}
                                     for shape, bits in zip(shapes, rest[1:4])]})
    if len(morphs) != len(recipes) or any(not r["models"] for r in recipes):
        raise FormatError("Character helper returned incomplete recipes")
    return {"records": recipes}, {"records": morphs}


def gvm_names(data):
    """Texture names of a GVM bank, in member order: GVMH, u32 LE size, u16 BE flags, u16 BE count, then per entry a
    u16 id, the name (28 bytes, flags 8), format (2, flags 4), dimensions (2, flags 2), global index (4, flags 1)."""
    flags, count = struct.unpack_from(">HH", data, 8)
    p, out = 12, []
    for _ in range(count):
        p += 2
        out.append(data[p:p + 28].split(b"\0")[0].decode("ascii", "replace") if flags & 8 else None)
        p += (28 if flags & 8 else 0) + (2 if flags & 4 else 0) + (2 if flags & 2 else 0) + (4 if flags & 1 else 0)
    return out


# The three package-id tables of TCCPlayerTexCtrl (24 story characters each; 64 = no package): the body texture list
# (80421DB8 in PAL, read by GetPortraitTexIdForClass), the hair / cap list (80421E78, GetFaceTexIdForClass) and the
# head list (80421E18, GetBodyTexIdForClass) - by the packages' contents; Ghidra's getter names do not describe them.
# Found by content so every region's DOL works.
STORY_TABLES = {
    "body": [0, 3, 6, 8, 11, 13, 15, 18, 21, 24, 26, 29, 32, 35, 38, 40, 43, 45, 47, 50, 53, 56, 58, 61],
    "accessory": [2, 5, 64, 10, 64, 64, 17, 20, 23, 64, 28, 31, 34, 37, 64, 42, 64, 64, 49, 52, 55, 64, 60, 63],
    "head": [1, 4, 7, 9, 12, 14, 16, 19, 22, 25, 27, 30, 33, 36, 39, 41, 44, 46, 48, 51, 54, 57, 59, 62],
}


def story_tables(dol):
    """The package-id tables, read from this disc's DOL where the PAL values are found (None when they are not)."""
    data = dol.data
    out = {}
    for role, values in STORY_TABLES.items():
        sig = struct.pack(">24I", *values)
        at = data.find(sig)
        if at < 0 or data.find(sig, at + 1) >= 0:
            return None
        out[role] = list(struct.unpack_from(">24I", data, at))
    return out


def story_texture_banks(report):
    """CardPlayerTex.afs (AFS partition 0xB2, PSO3_SysInit_PlayerTexAfs_Init 802C8D24): per story character a body,
    head and hair/cap GVM (PRS) of prebuilt, recoloured copies of the textures its appearance names, the names
    prefixed "h_" (Hunters) / "d_" (Arkz). Returns {AFS ordinal: [(stored name, bank asset, member ordinal, offset,
    size, sha256)] in member order}."""
    banks = {}
    for g in report["assets"]:
        if g["kind"] != "GVM texture bank" or g["locator"][0].get("path", "").casefold() != "cardplayertex.afs":
            continue
        entry = g["locator"][1].get("ordinal")
        data = resolve(report, g["id"])
        names = gvm_names(data)
        kids = {a["locator"][-1].get("ordinal"): a for a in report["assets"]
                if a["parent"] == g["id"] and a["kind"] == "GX texture/palette"}
        members = []
        for ordinal, name in enumerate(names):
            kid = kids.get(ordinal)
            if kid is None:
                members = None
                break
            step = kid["locator"][-1]
            members.append((name or "", g["id"], ordinal, step["offset"], step["size"], kid["sha256"]))
        if members:
            banks[entry] = members
    return banks


def _plain(name):
    return name[2:] if name[:2] in ("h_", "d_") else name


def story_textures(report, dol, textures, cache):
    """A story character's live textures. TCCPlayerTexCtrl_Update (802C9BC0) loads three CardPlayerTex packages for
    the story-character index a quest script sets (QOp npc_crptalk / 6x69 NPC control, setter 802C9A14) and installs
    each package's texture list in place of the list the appearance built: the model's texture slots then index the
    package, in its member order. This is how Kranz is blue with red hair and Break brown-haired in the city while the
    costume textures their appearances name (plDtex 05z, plKtex hair) are purple and grey.

    The quest decides the index, not the appearance record, so it is identified here by the packages themselves: a
    role whose package holds exactly the record's non-core texture names (prefix aside) allows that index; exactly one
    index must be allowed by every matching role. Only the 24 story characters (npcplayerchar.dat 0-23) are tried. Each role then takes its package (none -
    id 64 - keeps the record's own list). None when there is no unique index (a player-made or generic appearance)."""
    if "banks" not in cache:
        cache["banks"] = story_texture_banks(report)
        cache["tables"] = story_tables(dol) if cache["banks"] else None
    banks, tables = cache["banks"], cache["tables"]
    if not banks or not tables:
        return None
    matches = {}
    for role, entries in textures.items():
        wanted = {e["requested_name"] for e in entries if not e["requested_name"].startswith("pxtZc")}
        if role not in tables or not wanted:
            continue
        hits = {i for i, entry in enumerate(tables[role]) if banks.get(entry) and
                {_plain(m[0]) for m in banks[entry] if not _plain(m[0]).startswith("pxtZc")} == wanted}
        if hits:
            matches[role] = hits
    # The index is the one every matching role allows (Break's head package exists on both sides; his body and hair
    # are Arkz only). Packages may name a sibling variant (Viviana's body 02b for her record's 02c, Relmitos's head)
    # or nothing at all (Orland's body): the game installs them whole regardless.
    if not matches:
        return None
    indices = set.intersection(*matches.values())
    if len(indices) != 1:
        return None
    index = indices.pop()
    out, side = {}, None
    for role, entries in textures.items():
        entry = tables[role][index] if role in tables else 64
        members = banks.get(entry)
        if entry == 64 or not members:
            out[role] = entries
            continue
        out[role] = []
        for stored, asset, ordinal, offset, size, sha in members:
            side = side or (stored[0] if stored[:2] in ("h_", "d_") else None)
            out[role].append({"requested_name": _plain(stored) or f"CardPlayerTex #{entry}:{ordinal}",
                              "bank": "CardPlayerTex.afs #%d" % entry, "bank_asset": asset, "ordinal": ordinal,
                              "offset": offset, "size": size, "sha256": sha, "story_texture": stored})
    note = ("Story character %d: textures from CardPlayerTex.afs%s, the recoloured lists the game installs over the "
            "appearance's own" % (index, {"h": " (Hunters side)", "d": " (Arkz side)"}.get(side, "")))
    return {"textures": out, "note": note, "story_index": index}


# The part-loader slots a story model fills, in the order of its table entry's three indices: TCCPlayerTexCtrl state 10
# writes them over PSO3_TCCPlayerTexCtrl_GetPortraitSource (802C9AB8), which is the part loader's +0x498 (hair, mask
# 0x10), +0x49C (cap, mask 8) and +0x4A0 (head) - the slots PSO3_TChCrLoad_RequestModel (80185564) filled.
STORY_MODEL_ROLES = ("hair", "cap", "head")


def story_models(dol, addresses, index):
    """The models a story character's hair, cap and head are swapped for, or None. TCCPlayerTexCtrl_Update (802C9BC0,
    port_TCCPlayerTexCtrl_Update in render/cardhud.c) loads, after the CardPlayerTex packages, the BML named by
    PSO3_TCCPlayerTexCtrl_GetModelForClass (802C9B48: GAME_PLAYER_TEX_SLOTS 804810A8 [story index] -> entry
    {TBinModel record {BML name, ..}, s32 x 3}) with TBinModel_LoadByName (kind 2), then in state 10 clears the three
    part slots and puts model `index` of that BML (its +0x430 model list, 16 bytes per model, +8) into each slot whose
    index is not -1. A cleared slot draws nothing. So Sil'fer's bushy plBhai01 is loaded but replaced by the ponytail
    h_b_n_hair.nj (bm_cardplayer_h_b_parts.bml model 0), and her head by model 1. Seven of the 24 indices have an
    entry (PAL, USA, Japan); the rest keep the loader's parts. Returns {"bml": name, "slots": {role: ordinal|None}}."""
    table = addresses.get("story_models")
    if table is None or not 0 <= index < 24:
        return None
    entry = dol.u32(table + index * 4)
    if not entry:
        return None
    name = dol.cstr(dol.u32(dol.u32(entry))).decode("ascii")
    if not name.lower().endswith(".bml"):
        raise FormatError("Story model table does not name a BML on this build")
    slots = {}
    for i, role in enumerate(STORY_MODEL_ROLES):
        value = struct.unpack(">i", struct.pack(">I", dol.u32(entry + 4 + 4 * i)))[0]
        if not -1 <= value < 16:
            raise FormatError("Story model table holds an invalid model index on this build")
        slots[role] = None if value == -1 else value
    return {"bml": name, "slots": slots}


def apply_story_models(report, row, models, cache):
    """Point a recipe's hair / cap / head at the story model's BML members (story_models). The loader's own parts stay
    in row["appearance_parts"]: the game still loads them, and its proportion blend still runs on the requested head
    (ChrCreate_LoadAndBlendModel 80185324 blends at load, before the swap), so the story head is drawn unmorphed."""
    key = models["bml"].casefold()
    if key not in cache:
        roots = [a for a in report["assets"] if a["depth"] == 0 and a["name"].casefold() == key]
        if len(roots) != 1:
            raise FormatError("Missing or ambiguous story model archive: " + models["bml"])
        members = {}
        for a in report["assets"]:
            if a["parent"] == roots[0]["id"] and a["kind"] == "Ninja model" and a["locator"][-1].get("part") == "model":
                members[a["locator"][-1].get("ordinal")] = a
        cache[key] = (roots[0], members)
    bml, members = cache[key]
    row["appearance_parts"] = {role: row["parts"][role] for role in STORY_MODEL_ROLES if role in row["parts"]}
    for role in STORY_MODEL_ROLES:
        ordinal = models["slots"][role]
        if ordinal is None:
            row["parts"].pop(role, None)   # the slot is cleared: nothing drawn there
            continue
        member = members.get(ordinal)
        if member is None:
            raise FormatError(f"No model {ordinal} in {bml['name']}")
        row["parts"][role] = {
            "requested_name": member["name"],
            "candidate_assets": [{"id": member["id"], "sha256": member["sha256"], "locator": member["locator"]}],
            "selected_asset": member["id"],
            "selection_basis": (f"Story model: TCCPlayerTexCtrl_Update loads {bml['name']} and puts its model {ordinal} "
                                f"in the {role} slot in place of the loader's part"),
            "story_model": {"bml": bml["name"], "bml_asset": bml["id"], "ordinal": ordinal}}
    kept = [r for r in STORY_MODEL_ROLES if models["slots"][r] is not None]
    row["model_source"] = (f"Story character {row.get('story_index')}: {', '.join(kept)} from {bml['name']} "
                           "(drawn as stored; the proportion blend reaches the body only)"
                           + (f"; {', '.join(r for r in STORY_MODEL_ROLES if r not in kept)} slot cleared"
                              if len(kept) < len(STORY_MODEL_ROLES) else ""))


def resolve_records(report, recipes, dol, morphs=None, addresses=None):
    """Requested names -> disc files, texture archive ordinals and morph shapes (all read-only)."""
    addresses = addresses or table_addresses(region_of(report))
    from .game_profiles import is_ep12
    ep12 = is_ep12(report)   # Episode I&II has no story characters (its records 0-23 are ordinary appearances)
    by_name = defaultdict(list)
    for asset in report["assets"]:
        by_name[asset["name"].casefold()].append(asset)
    tables, archives, appearance_data, result, model_cache, morph_bank = {}, {}, {}, [], {}, None
    story_cache = {}
    morph_index = {(r.get("disc"), r.get("table"), r.get("index")): r for r in (morphs or {}).get("records", []) if "disc" in r}
    for identity in recipes["records"]:
        if identity.get("disc") != report["identity"]["disc_id"]:
            continue
        table_name = identity["table"]
        if identity.get("serialized_visual") is not None:   # a character from a save file (custom_records)
            raw = bytes(identity["serialized_visual"])
        else:
            if table_name not in appearance_data:
                asset = next(a for a in by_name[table_name] if a["depth"] == 0)
                appearance_data[table_name] = resolve(report, asset["id"])
            raw = appearance_data[table_name][identity["index"] * 80:(identity["index"] + 1) * 80]
        cls = raw[0x31]
        if cls not in tables:
            # The class texture partition table: {id, count, archive name, ordered name pointers}, 19 x 16 bytes.
            at = addresses["texture_partitions"] + cls * 16
            count, names = dol.u32(at + 4), dol.u32(at + 12)
            bank = dol.cstr(dol.u32(at + 8)).decode("ascii")
            suffixes = defaultdict(list)
            for i in range(count):
                suffixes[dol.cstr(dol.u32(names + i * 4)).decode("ascii")[3:]].append(i)
            tables[cls] = (bank, count, suffixes)
        bank, count, suffixes = tables[cls]
        if bank not in archives:
            asset = next(a for a in by_name[bank.casefold()] if a["depth"] == 0)
            data = resolve(report, asset["id"])
            layout = afs.layout(data)
            if len(layout.entries) != count:
                raise FormatError("Runtime texture list / archive count mismatch")
            archives[bank] = (asset, data, layout)
        asset, data, layout = archives[bank]
        row = {k: v for k, v in identity.items() if k not in ("models", "textures")}
        row.update({"class_index": cls, "appearance_sha256": hashlib.sha256(raw).hexdigest(),
                    "proportions": struct.unpack_from("<2f", raw, 0x48), "parts": {}, "textures": {}})
        for role, name in identity["models"].items():
            candidates = [a for a in by_name[name.casefold()] if a["kind"] == "Ninja model"]
            if not candidates:
                raise FormatError("Missing requested native model: " + name)
            row["parts"][role] = {"requested_name": name, "candidate_assets": [
                {"id": a["id"], "sha256": a["sha256"], "locator": a["locator"]} for a in candidates]}
            # 80184E30 -> TBinModel_CtorLoadLists(kind=6) -> 8004D9EC opens the requested .nj through ADXF_Open.
            # The host's current-directory/root lookup searches FST files, never BML members.
            direct = [a for a in candidates if len(a["locator"]) == 1 and a["locator"][0]["op"] == "file"
                      and a["locator"][0]["path"].casefold() == name.casefold()]
            if len(direct) != 1:
                raise FormatError("Missing or ambiguous root character file: " + name)
            row["parts"][role]["selected_asset"] = direct[0]["id"]
            row["parts"][role]["selection_basis"] = "Native filename request; unique root FST file, not an embedded BML member"
            if role == "body":
                if direct[0]["id"] not in model_cache:
                    model_cache[direct[0]["id"]] = attachment_nodes(resolve(report, direct[0]["id"]))
                row["attachments"] = model_cache[direct[0]["id"]]
        for role, names in identity["textures"].items():
            row["textures"][role] = []
            for name in names:
                # 80184490 compares names after their first three characters.
                matches = suffixes[name[3:]]
                if len(matches) != 1:
                    raise FormatError("Missing or ambiguous character texture: " + name)
                ordinal = matches[0]
                offset, size = layout.entries[ordinal]
                payload = data[offset:offset + size]
                if b"GVRT" not in payload[:64]:
                    raise FormatError("Expected a GameCube texture chunk at selected ordinal")
                row["textures"][role].append({"requested_name": name, "bank": asset["name"], "bank_asset": asset["id"],
                                              "ordinal": ordinal, "offset": offset, "size": size,
                                              "sha256": hashlib.sha256(payload).hexdigest()})
        # The 24 story characters are records 0-23 of npcplayerchar.dat (the tables' 24 indices); other appearances,
        # even one wearing a story character's costume, keep their own textures.
        story = (story_textures(report, dol, row["textures"], story_cache)
                 if identity["table"].casefold() == "npcplayerchar.dat" and identity["index"] < 24 and not ep12 else None)
        if story:
            row["textures"] = story["textures"]
            row["texture_source"] = story["note"]
            row["story_index"] = story["story_index"]
            models = story_models(dol, addresses, story["story_index"])
            if models:
                apply_story_models(report, row, models, story_cache.setdefault("models", {}))
        # Existing generated leaf ports 801857D8/80185808 select these sources.
        stride, start = dol.u32(addresses["morph_stride"] + cls * 4), dol.u32(addresses["morph_start"] + cls * 4)
        head = struct.unpack_from("<h", raw, 0x3E)[0]
        row["morph_sources"] = {"bank": "plZsmpnj.afs", "scope": "candidate shapes; actual three-way selection/blending pending",
                                "head_ordinals": [start + shape * stride + head for shape in range(7)],
                                "body_ordinals": [start + (shape + 1) * stride - 1 for shape in range(7)]}
        if morphs is not None:
            selection = morph_index.get((identity["disc"], identity["table"], identity["index"]))
            if selection is None or selection["visual_sha256"] != hashlib.sha256(native_visual(raw)).hexdigest():
                raise FormatError("Missing or mismatched native morph recipe")
            if morph_bank is None:
                asset = next(a for a in by_name["plzsmpnj.afs"] if a["depth"] == 0)
                payload = resolve(report, asset["id"])
                morph_bank = (asset, payload, afs.layout(payload))
            asset, payload, layout = morph_bank
            row["morph_sources"].update(scope="Exact native selection and weights; final morphed mesh still pending",
                                        sector=selection["sector"], load_order=selection["load_order"], selected=[])
            for blend in selection["blend"]:
                shape = blend["shape"]
                part = dict(blend)
                for role, ordinal in [("head", start + shape * stride + head), ("body", start + (shape + 1) * stride - 1)]:
                    if not 0 <= ordinal < len(layout.entries):
                        raise FormatError("Morph ordinal outside native bank")
                    offset, size = layout.entries[ordinal]
                    chunk = payload[offset:offset + size]
                    nodes = model_node_records(chunk)
                    if not (1 <= len(nodes) <= 5 if role == "head" else len(nodes) == 64):
                        raise FormatError("Selected morph node count exceeds native assembly layout: " + str(len(nodes)))
                    part[role] = {"bank_asset": asset["id"], "ordinal": ordinal, "offset": offset, "size": size,
                                  "sha256": hashlib.sha256(chunk).hexdigest(), "node_count": len(nodes)}
                row["morph_sources"]["selected"].append(part)
        result.append(row)
    return {"identity": report["identity"],
            "scope": "Verified part files, attachment nodes and texture ordinals; " +
                     ("exact morph selection/weights; " if morphs is not None else "morph selection pending; ") +
                     "final morphed geometry/skin/import still pending",
            "records": result,
            "counts": {"appearances": len(result), "model_parts": sum(len(r["parts"]) for r in result),
                       "texture_references": sum(len(t) for r in result for t in r["textures"].values()),
                       "texture_banks": len(archives)}}


def cache_file(report):
    from .index_cache import default_directory
    identity = report["identity"]
    key = hashlib.sha256(json.dumps([identity[k] for k in ("disc_id", "revision", "fst_sha256", "header_sha256")]).encode()).hexdigest()[:16]
    return default_directory().parent / "characters" / f"{identity['disc_id']}_{key}_{report_fingerprint(report)[:12]}_v{VERSION}.json"


def report_fingerprint(report):
    """The cache holds asset ids, which number one scan's asset list: two reports of the same disc (another Modkit
    version or scan) can number them differently, so the cache is also keyed by the list itself."""
    digest = hashlib.sha256()
    for a in report["assets"]:
        digest.update(f"{a['parent']}|{a['name']}|{a['sha256']}\n".encode("utf-8", "surrogatepass"))
    return digest.hexdigest()


def custom_records(report, items, bridge=None):
    """Assembly-ready records for appearance records that are not in a disc table - the characters of a memory-card
    save (savefiles.py). items: [{"table": label, "index": n, "name": str, "visual": 0x50 bytes, native big-endian}].
    The same ported routines as the disc's appearances (character_bridge recipe job: part files, texture names,
    proportion sector and weights), then resolve_records with the record carried along (serialized_visual, in the
    tables' little-endian form) in place of a table row. Not cached."""
    if not items:
        return []
    dol = GameDol(resolve(report, find_root(report, "PsoV3.dol")["id"]))
    for item in items:
        if len(item["visual"]) != 80:
            raise FormatError("An appearance record is 0x50 bytes")
    text = run_bridge(memory_image(dol, region_of(report)), [bytes(i["visual"]) for i in items], bridge)
    disc = report["identity"]["disc_id"]
    recipes = [{"disc": disc, "table": i["table"], "index": i["index"], "name": i["name"],
                "serialized_visual": native_visual(bytes(i["visual"])), "models": {}, "textures": {}} for i in items]
    morphs = []
    for line in text.splitlines():
        kind, index, *rest = line.split("\t")
        row = recipes[int(index)]
        if kind == "M":
            row["models"][{"64": "body", "32": "head", "16": "hair", "8": "cap"}[rest[0]]] = rest[1]
        elif kind == "T":
            row["textures"].setdefault({"0": "accessory", "1": "head", "2": "body"}[rest[0]], []).append(rest[1])
        elif kind == "W":
            sector = int(rest[0])
            shapes = sector_shapes(sector)
            morphs.append({"disc": disc, "table": row["table"], "index": row["index"],
                           "visual_sha256": hashlib.sha256(bytes(items[int(index)]["visual"])).hexdigest(),
                           "sector": sector, "load_order": sorted(shapes),
                           "blend": [{"shape": shape, "weight_bits": bits, "weight": struct.unpack(">f", bytes.fromhex(bits))[0]}
                                     for shape, bits in zip(shapes, rest[1:4])]})
    if len(morphs) != len(recipes) or any(not r["models"] for r in recipes):
        raise FormatError("Character helper returned incomplete recipes")
    return resolve_records(report, {"records": recipes}, dol, {"records": morphs})["records"]


def build(report, bridge=None, use_cache=True):
    """Verified character recipes for the disc, built once and cached (keyed by disc identity)."""
    region_of(report)   # refuses a build whose game tables are not known (Episode I&II for now)
    path = cache_file(report)
    if use_cache and path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if (cached.get("version") == VERSION and cached.get("identity") == report["identity"]
                    and cached.get("report_fingerprint") == report_fingerprint(report)):
                return cached
        except (OSError, ValueError):
            pass
    dol_asset = find_root(report, "PsoV3.dol")
    dol = GameDol(resolve(report, dol_asset["id"]))
    recipes, morphs = native_recipes(report, dol, bridge)
    result = resolve_records(report, recipes, dol, morphs)
    from .game_profiles import is_ep12
    if is_ep12(report):
        # Episode I&II: the NPC model files (phase 3); the Episode III class list and its evidence do not apply.
        result["field_npcs"] = ep12_field_npcs(report)
        result["ep12"] = True
    else:
        result["field_npcs"] = field_npcs(report, dol)
    add_sharing(report, dol, result)
    result.update(version=VERSION, report_fingerprint=report_fingerprint(report), dol_sha256=hashlib.sha256(dol.data).hexdigest(),
                  method="Ported routines over the disc's PsoV3.dol (character_bridge recipe job)")
    result = json.loads(json.dumps(result))   # the same form whether built now or read from the cache
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, result)
    except OSError:
        pass   # the cache is a convenience
    return result


# ---- field NPCs: the game's NPC object classes and the model each one draws ----
#
# From the PAL code (constructors, their loader records and TObjNpcBase_Render 800A6960). Labels name the class; the
# game gives these NPCs no display names. Two kinds:
#   "bml": the class's TBinModel record (a 16-byte record just before its vtable: {BML name, .., .., u16 models = 1})
#          is loaded by its constructor; the object draws model 0 (+0x430 table +8) with model 0's texture list (+0xC),
#          i.e. the BML's texture part bound by position.
#   "rel": Npc_Load*Body / LoadAssets creates the REL (FileEntry_Create -> RelFile_ApplyRelocations returns the root
#          list at the u32 at size-16) and loads the GVM named 0x14 bytes after it; the constructor draws **slot, the
#          first root, with that GVM's texture list (by position).
# TObjNpcBase_Render draws them with TObjMotion_DrawSkinned or Nj_DrawObjectEnvMap: chunk models.
FIELD_NPCS = [
    ("Female NPC (base)", "TObjNpcFemaleBase", "bml", "bm_n_ebw_i_body.bml", "804479C0"),
    ("Female NPC (child)", "TObjNpcFemaleChild", "bml", "bm_n_ecw_i_body.bml", "80447B38"),
    ("Female NPC (dwarf)", "TObjNpcFemaleDwarf", "bml", "bm_n_efsw_i_body.bml", "80447CB0"),
    ("Female NPC (fat)", "TObjNpcFemaleFat", "bml", "bm_n_efw_i_body.bml", "80447E28"),
    ("Female NPC (macho)", "TObjNpcFemaleMacho", "bml", "bm_n_emw_i_body.bml", "80447FA0"),
    ("Female NPC (old)", "TObjNpcFemaleOld", "bml", "bm_n_eow_i_body.bml", "80448118"),
    ("Female NPC (tall)", "TObjNpcFemaleTall", "bml", "bm_n_etw_i_body.bml", "80448290"),
    ("Male NPC (base)", "TObjNpcMaleBase", "bml", "bm_n_ebm_i_body.bml", "80448988"),
    ("Male NPC (child)", "TObjNpcMaleChild", "bml", "bm_n_ecm_i_body.bml", "80448B00"),
    ("Male NPC (dwarf)", "TObjNpcMaleDwarf", "bml", "bm_n_efsm_i_body_3.bml", "80448C78"),
    ("Male NPC (fat)", "TObjNpcMaleFat", "bml", "bm_n_efm_i_body.bml", "80448DF0"),
    ("Male NPC (macho)", "TObjNpcMaleMacho", "bml", "bm_n_emm_i_body.bml", "80448F68"),
    ("Male NPC (old)", "TObjNpcMaleOld", "bml", "bm_n_eom_i_body.bml", "804490E0"),
    ("Male NPC (tall)", "TObjNpcMaleTall", "bml", "bm_n_etm_i_body.bml", "80449258"),
    ("Soldier NPC (base)", "TObjNpcSoldierBase", "bml", "bm_n_gunb2_i_body.bml", "80449950"),
    ("Soldier NPC (macho)", "TObjNpcSoldierMacho", "bml", "bm_n_gunm_i_body.bml", "80449AC8"),
    ("Secretary", "TObjNpcSecretaryBase", "bml", "bm_n_hisyo_i_body.bml", "804867B8"),
    ("Governor", "TObjNpcGovernorBase", "bml", "bm_n_soutoku_i_body.bml", "804881F8"),
    ("Governor (dark side)", "TObjNpcHeroGovernor", "bml", "bm_n_soutoku_dark_body.bml", "804849E8 (loader 802E79A0, side flag set)"),
    ("Governor (hero side)", "TObjNpcHeroGovernor", "bml", "bm_n_soutoku_hero_body.bml", "804849D0 (loader 802E79A0, side flag clear)"),
    # Classes whose BML holds several models; the object's variant picks the entry (SelectModelEntry /
    # GetModelEntry), and the side flag at r13-0x4408 picks the hero (0) or dark archive.
    ("Scientist (hero side, model 0)", "TObjNpcHeroScientist", "bml", "bm_hkenk_body.bml", "80483A74 (loader 802E0CA4)", 0),
    ("Scientist (hero side, model 1)", "TObjNpcHeroScientist", "bml", "bm_hkenk_body.bml", "80483A74 (loader 802E0CA4)", 1),
    ("Scientist (hero side, model 2)", "TObjNpcHeroScientist", "bml", "bm_hkenk_body.bml", "80483A74 (loader 802E0CA4)", 2),
    ("Scientist (hero side, model 3)", "TObjNpcHeroScientist", "bml", "bm_hkenk_body.bml", "80483A74 (loader 802E0CA4)", 3),
    ("Scientist (dark side, model 0)", "TObjNpcHeroScientist", "bml", "bm_dkenk_body.bml", "80483A98 (loader 802E0CA4)", 0),
    ("Scientist (dark side, model 1)", "TObjNpcHeroScientist", "bml", "bm_dkenk_body.bml", "80483A98 (loader 802E0CA4)", 1),
    ("Scientist (dark side, model 2)", "TObjNpcHeroScientist", "bml", "bm_dkenk_body.bml", "80483A98 (loader 802E0CA4)", 2),
    ("Scientist (dark side, model 3)", "TObjNpcHeroScientist", "bml", "bm_dkenk_body.bml", "80483A98 (loader 802E0CA4)", 3),
    ("Aide (hero side, model 0)", "TObjNpcHeroAide", "bml", "bm_hhosa_body.bml", "80486268 (loader 802F552C)", 0),
    ("Aide (hero side, model 1)", "TObjNpcHeroAide", "bml", "bm_hhosa_body.bml", "80486268 (loader 802F552C)", 1),
    ("Aide (hero side, model 2)", "TObjNpcHeroAide", "bml", "bm_hhosa_body.bml", "80486268 (loader 802F552C)", 2),
    ("Aide (dark side, model 0)", "TObjNpcHeroAide", "bml", "bm_dhosa_body.bml", "80486288 (loader 802F552C)", 0),
    ("Aide (dark side, model 1)", "TObjNpcHeroAide", "bml", "bm_dhosa_body.bml", "80486288 (loader 802F552C)", 1),
    ("Aide (dark side, model 2)", "TObjNpcHeroAide", "bml", "bm_dhosa_body.bml", "80486288 (loader 802F552C)", 2),
    ("Walking meka (hero)", "TObjNpcWalkingMeka_Hero", "bml", "bm_obj_npc_meka_walk_hero.bml", "8047E404 (loader 8027274C)"),
    ("Walking meka (dark)", "TObjNpcWalkingMeka_Dark", "bml", "bm_obj_npc_meka_walk_dark.bml", "8047E494 (loader 8027212C)"),
    # The flying mekas (TOFlyMekaHero / Dark, bm_obj_npc_meka_fly_*.bml) are scenery objects with GX models: not listed.
    ("NPC ARW00", "TObjNpcARW00", "rel", ("npc_f00_data.rel", "n_f00_w_body.gvm"), "PSO3_Npc_LoadF00Body 800A55B0"),
    ("NPC HFW00", "TObjNpcHFW00", "rel", ("npc_g00_data.rel", "n_g00_body.gvm"), "PSO3_TObjNpcHFW00_LoadAssets 800A7DE0"),
    ("NPC HHM00", "TObjNpcHHM00", "rel", ("npc_a00_data.rel", "n_a00_w_body.gvm"), "PSO3_Npc_LoadA00Body 800A7FB4"),
    ("NPC NFM00", "TObjNpcNFM00", "rel", ("npc_h00_data.rel", "n_h00_body.gvm"), "PSO3_Npc_LoadH00Body 800A8F88"),
    ("NPC NFM01", "TObjNpcNFM01", "rel", ("npc_h01_data.rel", "n_h01_e_body.gvm"), "PSO3_Npc_LoadH01Body 800A915C"),
    ("NPC NFW00", "TObjNpcNFW00", "rel", ("npc_i00_data.rel", "n_i00_body.gvm"), "PSO3_Npc_LoadI00Body 800A9330"),
    ("NPC NHW00", "TObjNpcNHW00", "rel", ("npc_b00_data.rel", "n_b00_body.gvm"), "PSO3_Npc_LoadB00Body 800A9504"),
]


# The NPC asset module table at 0x80438D70 (load / release pairs) lists every NPC model loader: the classes above.
# Other NPC-looking files on the disc are named by no code and no data file (searched on 2026-11-03), so this game does
# not load them. They are listed anyway (UNUSED_NPCS, rows marked "unused"), read the same way as the field NPCs: a BML's
# model 0 with its GVM by position, or a REL's first root with the GVM of the same letter.
UNUSED_NPCS = [(f"Unused: {stem}", "bml", f"bm_{stem}_body.bml") for stem in (
    "n_kanteib_i", "n_kanteib2_i", "n_kanteif_i", "n_kanteif2_i", "n_kanteifs_i", "n_kanteifs2_i", "n_kanteio_i",
    "n_kanteio2_i", "n_kanteit_i", "n_kanteit2_i", "n_hakase_i", "n_nurse_i", "n_trunk_i", "n_delta_w", "n_elly_t",
    "n_karen_t", "n_leo_w", "n_michel_t", "n_nol_t", "n_paganini_t", "ncchild", "ncman", "ncwoman", "nctrunk",
    "nctrunk2", "gunsinei", "kenkyuw2")] + [("Unused: rico", "bml", "rico_body.bml")] + [
    (f"Unused: npc_{code}", "rel", (f"npc_{code}_data.rel", f"n_{code}_{side}_body.gvm")) for code, side in (
        ("b01", "e"), ("c01", "e"), ("d00", "w"), ("d01", "e"), ("e00", "w"), ("g01", "e"), ("i01", "e"))]


def field_npcs(report, dol):
    """The field NPC classes with the disc assets their models and textures come from. Every file must exist on the
    disc and be named in the disc's own game DOL (so a regional build that dropped or renamed one is caught)."""
    strings = dol.data
    rows = []
    unused = [(label, "Unused", kind, source, "named by no code or data: never loaded", 0, True)
              for label, kind, source in UNUSED_NPCS]
    for label, cls, kind, source, evidence, *more in FIELD_NPCS + unused:
        ordinal = more[0] if more else 0
        never = len(more) > 1
        files = (source,) if kind == "bml" else source
        for name in files:
            if not never and name.encode("ascii") + b"\0" not in strings:
                raise FormatError(f"{name} is not named in this disc's game DOL")
        if kind == "bml":
            bml = find_root(report, source)
            members = [a for a in report["assets"] if a["parent"] == bml["id"]]
            model = [a for a in members if a["kind"] == "Ninja model" and a["locator"][-1].get("part") == "model"
                     and a["locator"][-1].get("ordinal") == ordinal]
            texture = [a for a in members if a["kind"] == "GVM texture bank" and a["locator"][-1].get("ordinal") == ordinal]
            if len(model) != 1:
                raise FormatError(f"No model {ordinal} in " + source)
            row = {"model_asset": model[0]["id"], "model_name": model[0]["name"], "container": source,
                   "texture_asset": texture[0]["id"] if texture else None, "texture_name": texture[0]["name"] if texture else None}
        else:
            rel, gvm = find_root(report, source[0]), find_root(report, source[1])
            row = {"model_asset": rel["id"], "model_name": rel["name"], "container": None,
                   "texture_asset": gvm["id"], "texture_name": gvm["name"]}
        rows.append(dict(row, name=label, cls=cls, kind=kind, evidence=evidence, binding="positional", model_ordinal=ordinal,
                         unused=never))
    return rows


EP12_NPC_BML = re.compile(r"(bm_n_|bm_nc|bm_npc_|rico_)\w*\.bml")
EP12_NPC_REL = re.compile(r"npc_([a-z]\d\d)_data\.rel")
EP12_NPC_CLASS = "Episode I&II NPC model"


def ep12_field_npcs(report):
    """Episode I&II field NPC models, from the disc's files alone (pso_ep3_caelum_modkit_ep12.md phase 3).

    The classes that load them and which quests place them live in the Episode I&II executable and are not traced yet,
    so each row is a model file, labelled by its file: every model of the NPC BMLs (bm_n_*, bm_nc*, bm_npc_*, rico_*)
    with the GVM member of the same entry, and every npc_XNN_data.rel with its n_XNN*_body.gvm (one per code on the
    four builds). The same rules as field_npcs read them: BML model / texture member by ordinal, REL first root,
    textures bound by position. Copies of these files inside GSL archives are not listed (a GSL copy wins while its
    area is loaded; Build Changed Files writes them, phase 5)."""
    roots = [a for a in report["assets"][:report["assets_count"]] if a["depth"] == 0]
    by_name = {a["name"].lower(): a for a in roots}
    rows = []
    for asset in sorted(roots, key=lambda a: a["name"].lower()):
        name = asset["name"].lower()
        if EP12_NPC_BML.fullmatch(name):
            members = [a for a in report["assets"] if a["parent"] == asset["id"]]
            models = sorted((a for a in members if a["kind"] == "Ninja model" and a["locator"][-1].get("part") == "model"),
                            key=lambda a: a["locator"][-1].get("ordinal", 0))
            for model in models:
                ordinal = model["locator"][-1].get("ordinal", 0)
                texture = next((a for a in members if a["kind"] == "GVM texture bank"
                                and a["locator"][-1].get("ordinal") == ordinal), None)
                label = asset["name"] + (f" (model {ordinal})" if len(models) > 1 else "")
                rows.append({"model_asset": model["id"], "model_name": model["name"], "container": asset["name"],
                             "texture_asset": texture["id"] if texture else None,
                             "texture_name": texture["name"] if texture else None, "name": label,
                             "cls": EP12_NPC_CLASS, "kind": "bml", "model_ordinal": ordinal, "binding": "positional",
                             "evidence": "NPC model file on the disc; the Episode I&II class that loads it is not traced yet",
                             "unused": False})
            continue
        match = EP12_NPC_REL.fullmatch(name)
        if match:
            code = match.group(1)
            banks = sorted(n for n in by_name if re.fullmatch(rf"n_{code}(_[a-z])?_body\.gvm", n))
            bank = by_name[banks[0]] if len(banks) == 1 else None
            rows.append({"model_asset": asset["id"], "model_name": asset["name"], "container": None,
                         "texture_asset": bank["id"] if bank else None, "texture_name": bank["name"] if bank else None,
                         "name": asset["name"], "cls": EP12_NPC_CLASS, "kind": "rel", "model_ordinal": 0,
                         "binding": "positional", "unused": False,
                         "evidence": "NPC model REL on the disc with its texture bank by code; class not traced yet"})
    return rows


def rel_root(data):
    """The first object of a REL's root list (RelFile_ApplyRelocations: the u32 at size-16 locates the list)."""
    if len(data) < 0x40:
        raise FormatError("REL too small")
    slot = struct.unpack_from(">I", data, len(data) - 16)[0]
    if not 0 < slot <= len(data) - 4:
        raise FormatError("REL root list outside the file")
    root = struct.unpack_from(">I", data, slot)[0]
    if not 0 <= root <= len(data) - 0x34:
        raise FormatError("REL root object outside the file")
    return root


def npc_mesh(report, npc, assembly=None):
    """Preview geometry of a field NPC as the game draws it by default: the motion traversal of npc_assembly's nodes
    (rest pose), chunk models, texture list bound by position. The same walk the skinned glTF export uses.
    assembly: npc_assembly's result posed at a motion frame (character_animation.posed_assembly) to draw that pose."""
    from . import model_export
    from .character_gltf import collect
    assembly = assembly or npc_assembly(report, npc)
    joints, triangles, _ = collect(assembly)
    groups = model_export.Groups()
    for (role, slot), corners in triangles:
        groups.add(slot, [c[:4] for c in corners])
    if not any(g["indices"] for g in groups.by_texture.values()):
        raise FormatError("No geometry in " + npc["model_name"])
    images = {slot: picture for slot, (picture, _) in assembly["parts"]["model"]["texture_images"].items()
              if slot in groups.by_texture}
    mesh = model_export.preview_mesh(groups, images)
    mesh["name"] = npc["name"]
    # The chunk strip drawers ignore a strip's winding sign (ninja_state.c), and the field NPC BMLs mix windings, so
    # the game must draw them without back-face culling (TObjNpcBase_Render sets no cull mode): no culling here either.
    mesh["cull"] = False
    missing = sorted(s for s in groups.by_texture if s is not None and s not in images)
    return mesh, {"missing": missing, "empty_in_game": [], "triangles": len(mesh["faces"])}


def npc_assembly(report, npc, overrides=None):
    """A field NPC in the assembly form character_gltf exports: one part, its native nodes as joints (the motion
    traversal the game draws it with outside scene 0xF), its GVM's images bound by position."""
    from .character_assembly import rest_nodes, skin_records
    from .character_morph import model_payload
    from .textures import image
    from .formats import children
    from .character_assembly import with_baseline
    overrides = with_baseline(overrides)
    data = (overrides or {}).get(npc["model_asset"]) or resolve(report, npc["model_asset"])
    if npc["kind"] == "rel":
        payload, root = data, rel_root(data)
    else:
        payload, root = model_payload(data), 0
    # TObjNpcBase_Ctor sets +0x394 = 1 only in scene 0xF; otherwise TObjNpcBase_Render takes TObjMotion_DrawSkinned,
    # the motion traversal: every node, full rest SRT (rest_nodes motion=True). That default is used here.
    nodes = rest_nodes(payload, motion=True, root=root)
    images = {}
    if npc["texture_asset"] is not None:
        bank = (overrides or {}).get(npc["texture_asset"]) or resolve(report, npc["texture_asset"])
        for slot in range(len(list(children("bank.gvm", bank)))):
            images[slot] = (image(bank, slot), {"bank": npc["texture_name"], "bank_asset": npc["texture_asset"],
                                                "ordinal": slot, "binding": "position"})
    part = {"instance_id": f"{report['identity']['disc_id']}:{npc['cls']}", "source_asset": npc["model_asset"],
            "source_sha256": hashlib.sha256(data).hexdigest(), "payload": payload, "nodes": nodes,
            "skin_records": skin_records(payload, nodes), "attachment_body_node": None, "textures": [],
            "motion": True, "texture_images": images}
    return {"identity": {"disc": report["identity"]["disc_id"], "name": npc["name"], "class": npc["cls"],
                         "model": npc["model_name"], "container": npc["container"], "evidence": npc["evidence"]},
            "parts": {"model": part}}


# ---- who else loads a character's files ----
#
# Player characters: CharAppearance_ValidateAndFix (80186820, not ported; read from its decompile) is what the game runs
# on player appearances. It allows class 0..11, and per class each of costume / skin / face / head / hair (visual
# +0x38..+0x40) below the descriptor's count at +0 / +2 / +4 / +6 / +8 (0 when the count is 0). The loader then picks
# the body file at descriptor +0x1C (one per class), the head from the +0x18 table by head choice, hair and cap from the
# +0x10 / +0x14 tables by hair choice. So a part file is shared with player characters when such a choice selects it.
# The lobby and battles load these loose .nj files (seen in the normal_opponent_pal replay); the character creation
# menu loads its own copies from pl?nj.bml (seen in the character_Creation replay), byte-identical on the disc.

APPEARANCE_FIELDS = ("costume", "skin", "face", "head", "hair")


def descriptor_counts(dol, table, cls):
    entry = table + cls * DESCRIPTOR_STRIDE
    return {f: struct.unpack(">h", dol.data[dol.a2f(entry + 2 * i):dol.a2f(entry + 2 * i) + 2])[0]
            for i, f in enumerate(APPEARANCE_FIELDS)}


def player_reach(dol, region):
    """{part file name (lower case): [{"class", "letter", "part", "choice"}]} for every player-selectable choice."""
    table = table_addresses(region)["descriptors"]
    reach = defaultdict(list)
    for cls in range(12):
        entry = table + cls * DESCRIPTOR_STRIDE
        counts = descriptor_counts(dol, table, cls)
        letter = chr(ord("A") + cls)
        reach[dol.cstr(dol.u32(entry + 0x1C)).decode("ascii").lower()].append(
            {"class": cls, "letter": letter, "part": "body", "choice": None})
        for part, at, field in (("head", 0x18, "head"), ("hair", 0x10, "hair"), ("cap", 0x14, "hair")):
            names = dol.u32(entry + at)
            if not names:
                continue
            for choice in range(counts[field] if counts[field] > 0 else 1):
                pointer = dol.u32(names + choice * 4)
                if pointer:
                    reach[dol.cstr(pointer).decode("ascii").lower()].append(
                        {"class": cls, "letter": letter, "part": part, "choice": choice})
    return reach


def appearance_valid_for_players(dol, region, raw):
    """Whether a player could create exactly this appearance (then its textures are player textures too)."""
    visual = native_visual(raw)
    cls = visual[0x31]
    if cls >= 12:
        return False
    counts = descriptor_counts(dol, table_addresses(region)["descriptors"], cls)
    for i, field in enumerate(APPEARANCE_FIELDS):
        value = struct.unpack_from(">h", visual, 0x38 + 2 * i)[0]
        if value < 0 or (counts[field] == 0 and value != 0) or (counts[field] > 0 and value >= counts[field]):
            return False
    return True


def texture_content_users(report):
    """{texture data hash: [(bank name, ordinal)]} over every NPC texture bank on the disc (bm_n_* archives' banks and
    n_*.gvm files). Texture packs replace by content, so equal data means one edit changes all of them."""
    from .formats import children
    users = defaultdict(list)
    for asset in report["assets"]:
        if asset["kind"] != "GVM texture bank":
            continue
        root = asset
        while root["parent"] is not None:
            root = report["assets"][root["parent"]]
        if not (asset["name"].lower().startswith("n_") or root["name"].lower().startswith("bm_n_")):
            continue
        try:
            for ordinal, (_, _, chunk) in enumerate(children("bank.gvm", resolve(report, asset["id"]))):
                data = chunk[16:] if chunk[:4] == b"GBIX" else chunk   # the global index is not texture data
                users[hashlib.sha256(data).hexdigest()].append((asset["name"], ordinal))
        except Exception:
            continue
    return users


def add_sharing(report, dol, result):
    """Annotate recipes and field NPCs with who else loads their files (see the notes above)."""
    region = region_of(report)
    reach = player_reach(dol, region)
    twins = defaultdict(list)
    for asset in report["assets"]:
        if asset["kind"] == "Ninja model" and asset["depth"] > 0:
            twins[asset["name"].lower()].append(asset)
    tables = {}
    for record in result["records"]:
        if record["table"] not in tables:
            tables[record["table"]] = resolve(report, find_root(report, record["table"])["id"])
        raw = tables[record["table"]][record["index"] * 80:(record["index"] + 1) * 80]
        record["player_creatable"] = appearance_valid_for_players(dol, region, raw)
        for role, part in record["parts"].items():
            name = part["requested_name"].lower()
            part["player_users"] = reach.get(name, [])
            source = report["assets"][part["selected_asset"]]
            part["menu_copies"] = [report["assets"][t["parent"]]["name"] for t in twins.get(name, [])
                                   if t["sha256"] == source["sha256"] and t["parent"] is not None
                                   and t["id"] != source["id"]]   # a story model is itself a BML member
    content = texture_content_users(report)
    for npc in result["field_npcs"]:
        npc["player_users"] = reach.get(npc["model_name"].lower(), [])
        shared = {}
        for key, owners in content.items():
            mine = [o for o in owners if o[0] == npc["texture_name"]]
            others = sorted({o[0] for o in owners if o[0] != npc["texture_name"]})
            for _, ordinal in mine:
                if others:
                    shared[str(ordinal)] = others
        npc["texture_shared_with"] = shared
    return result


def describe_players(users):
    """Player characters that load a part file, in words."""
    out = []
    for u in users:
        if u["part"] == "body":
            out.append(f"every class {u['letter']} player character (body)")
        else:
            out.append(f"class {u['letter']} player characters with {u['part']} choice {u['choice']}")
    return out


def sharing_warnings(characters, kind, entry):
    """Plain-language lines: what else changes if this character's files or textures are edited."""
    lines = []
    if kind == "npc":
        for role, part in entry["parts"].items():
            players = describe_players(part.get("player_users", []))
            others = [r["name"] for r in characters["records"] if r is not entry
                      and any(p.get("selected_asset") == part["selected_asset"] for p in r["parts"].values())]
            if players or others:
                lines.append(f"{part['requested_name']} ({role}) is also used by: " + "; ".join(players + others[:12])
                             + (" …" if len(others) > 12 else ""))
        if entry.get("player_creatable"):
            lines.append("Its textures (class archive) are player textures too: a player can create this exact appearance.")
        copies = sorted({c for part in entry["parts"].values() for c in part.get("menu_copies", [])})
        if copies:
            lines.append("The character creation menu loads its own identical copies (" + ", ".join(copies) +
                         "); edits show in the lobby and battles, not in that menu.")
    else:
        if entry.get("player_users"):
            lines.append(f"{entry['model_name']} is also used by: " + "; ".join(describe_players(entry["player_users"])))
        if entry.get("unused"):
            lines.append("This game never loads this NPC (no code or data names its files): edits have no effect in game.")
        loaded = {n["texture_name"].lower() for n in characters.get("field_npcs", []) if not n.get("unused")}
        for ordinal, banks in sorted(entry.get("texture_shared_with", {}).items(), key=lambda kv: int(kv[0])):
            used = [b for b in banks if b.lower() in loaded]
            unused = [b for b in banks if b.lower() not in loaded]
            if used:
                lines.append(f"Texture {entry['texture_name']} #{ordinal} has the same content as textures of other NPCs: "
                             + ", ".join(used) + " (texture packs replace by content, so those change too)")
            if unused:
                lines.append(f"Texture {entry['texture_name']} #{ordinal} also matches " + ", ".join(unused)
                             + " (files this game never loads; no effect in game)")
    return lines
