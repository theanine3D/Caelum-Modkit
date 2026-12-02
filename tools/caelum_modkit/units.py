"""Units of the Modkit's GLB files (0.7.42).

Every GLB the Modkit writes is in Blender metres at GAME_UNITS_PER_METRE game units per metre: 10, so a player is about
2 m tall and Blender's walk mode sees a scene at the height a character does. Before 0.7.42 scenes, props, static
models, collision, fog and placements were written at 20 game units per metre (half size) and characters, NPCs,
creatures and their parts at one file unit per game unit (ten times too big).

Imports accept files of either age:

- Metre files (scenes, placements, collision, props, static models, any model brought in with a Replace... button):
  normalize_metres() rescales the file's scene roots so the file is at INTERNAL_UNITS_PER_METRE (20), the scale the
  import code has always computed in; its tolerances and comparisons therefore do not change. A file says its scale in
  "game_units_per_metre" (asset / scene / node extras, Blender keeps the scene and node ones) or in a character
  export's provenance "units"; a file without it is a pre-0.7.42 Modkit export (20) when it carries Caelum extras, else
  a model made in Blender at today's scale (10).
- Character files (characters, NPCs, creatures, character parts; character_import.parse_glb): to_game_units() turns
  positions, shape-key offsets, joint translations, inverse binds and translation keys back into game units, so the
  import code sees what it always saw. The provenance "units" says the file's scale; without it a Caelum export is
  pre-0.7.42 (game units) and any other file is in metres. Rotations are never touched, so animations keep their
  shape; translation keys scale with the joints they move.
"""
import json
import struct

GAME_UNITS_PER_METRE = 10           # what every export writes
EXPORT_METRES = 1 / GAME_UNITS_PER_METRE   # file units per game unit in the exports
INTERNAL_UNITS_PER_METRE = 20       # what the metre-file import code computes in (its constants and tolerances)
LEGACY_UNITS_PER_METRE = 20         # metre files written before 0.7.42
KEY = "game_units_per_metre"
MARK = "caelum_units_normalized"


# ---- GLB container ----

def split(glb):
    """(json doc, rest bytes after the JSON chunk) of a GLB, or None when it is not one."""
    if len(glb) < 20 or glb[:4] != b"glTF":
        return None
    n = struct.unpack_from("<I", glb, 12)[0]
    if glb[16:20] != b"JSON" or 20 + n > len(glb):
        return None
    return json.loads(glb[20:20 + n]), glb[20 + n:]


def join(doc, rest):
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    out = bytearray(b"glTF" + struct.pack("<II", 2, 0) + struct.pack("<I", len(text)) + b"JSON" + text + rest)
    struct.pack_into("<I", out, 8, len(out))
    return bytes(out)


# ---- what a file says ----

def _extras(doc):
    yield doc.get("extras")
    yield (doc.get("asset") or {}).get("extras")
    for scene in doc.get("scenes", []):
        yield scene.get("extras")
    for node in doc.get("nodes", []):
        yield node.get("extras")


def declared_per_metre(doc):
    """The game units per metre a file declares, else None. Looks at "game_units_per_metre" in asset, scene and node
    extras (also one level down: caelum_scene, caelum_collision, caelum_placements ...) and at a character export's
    provenance "units" (file units per game unit)."""
    asset_extras = (doc.get("asset") or {}).get("extras")
    if isinstance(asset_extras, dict) and isinstance(asset_extras.get(KEY), (int, float)):
        return float(asset_extras[KEY])   # the asset's word first (a normalized file says so here)
    for extras in _extras(doc):
        if not isinstance(extras, dict):
            continue
        for holder in [extras] + [v for v in extras.values() if isinstance(v, dict)]:
            value = holder.get(KEY)
            if isinstance(value, (int, float)) and value > 0:
                return float(value)
            units = holder.get("units")
            if isinstance(units, dict) and isinstance(units.get("file_units_per_game_unit"), (int, float)) \
                    and units["file_units_per_game_unit"] > 0:
                return 1.0 / units["file_units_per_game_unit"]
    return None


def has_caelum_extras(doc):
    """True when the file came from a Modkit export (its Caelum extras survived Blender)."""
    for extras in list(_extras(doc)) + [m.get("extras") for m in doc.get("materials", [])]:
        if isinstance(extras, dict) and any(str(k).startswith("caelum") or k in ("id", "parts", "appearance") for k in extras):
            return True
    return False


# ---- metre files ----

def normalize_metres(glb):
    """A metre GLB rescaled to INTERNAL_UNITS_PER_METRE (unchanged when it already is, or is not a GLB)."""
    parts = split(glb)
    if parts is None:
        return glb
    doc, rest = parts
    asset_extras = (doc.get("asset") or {}).get("extras")
    if isinstance(asset_extras, dict) and asset_extras.get(MARK):
        return glb
    per = declared_per_metre(doc)
    if per is None:
        per = LEGACY_UNITS_PER_METRE if has_caelum_extras(doc) else GAME_UNITS_PER_METRE
    factor = per / INTERNAL_UNITS_PER_METRE   # file metres -> internal metres
    if factor != 1.0:
        scene = doc.get("scenes", [{}])[doc.get("scene", 0)] if doc.get("scenes") else {}
        for index in scene.get("nodes", []):
            node = doc["nodes"][index]
            if "matrix" in node:
                node["matrix"] = [v * factor if k < 15 and k % 4 != 3 else v for k, v in enumerate(node["matrix"])]
            else:
                node["scale"] = [x * factor for x in node.get("scale", [1, 1, 1])]
                node["translation"] = [x * factor for x in node.get("translation", [0, 0, 0])]
        for node in doc.get("nodes", []):   # fog distances are metres too
            extras = node.get("extras")
            if isinstance(extras, dict):
                for key in ("caelum_fog_near", "caelum_fog_far"):
                    if isinstance(extras.get(key), (int, float)):
                        extras[key] = extras[key] * factor
    doc.setdefault("asset", {}).setdefault("extras", {})
    if not isinstance(doc["asset"]["extras"], dict):
        doc["asset"]["extras"] = {}
    doc["asset"]["extras"].update({KEY: INTERNAL_UNITS_PER_METRE, MARK: True})
    return join(doc, rest)


def stamp(glb, per=GAME_UNITS_PER_METRE):
    """An exported GLB with its scale written into the asset and scene extras (Blender keeps the scene's)."""
    parts = split(glb)
    if parts is None:
        return glb
    doc, rest = parts
    asset = doc.setdefault("asset", {})
    if not isinstance(asset.get("extras"), dict):
        asset["extras"] = {}
    asset["extras"][KEY] = per
    for scene in doc.get("scenes", []):
        if not isinstance(scene.get("extras"), dict):
            scene["extras"] = {}
        scene["extras"][KEY] = per
    return join(doc, rest)


# ---- character files ----

def character_file_units(doc, provenance):
    """File units per game unit of a character / NPC / creature / part GLB."""
    units = (provenance or {}).get("units")
    if isinstance(units, dict) and isinstance(units.get("file_units_per_game_unit"), (int, float)) \
            and units["file_units_per_game_unit"] > 0:
        return float(units["file_units_per_game_unit"])
    per = declared_per_metre(doc)
    if per:
        return 1.0 / per
    return 1.0 if provenance else EXPORT_METRES   # a pre-0.7.42 export / a model made in Blender at today's scale


def to_game_units(doc, accessor, unit):
    """(doc copy, accessor) with every length in game units: POSITION and shape-key POSITION, node translations, the
    translation part of inverse binds and translation keys are divided by unit (file units per game unit)."""
    if unit == 1.0:
        return doc, accessor
    import copy
    scale = 1.0 / unit
    doc = copy.deepcopy(doc)
    for node in doc.get("nodes", []):
        if "matrix" in node:
            node["matrix"] = [v * scale if 12 <= k < 15 else v for k, v in enumerate(node["matrix"])]
        elif "translation" in node:
            node["translation"] = [v * scale for v in node["translation"]]
    vectors, matrices = set(), set()
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            if "POSITION" in prim.get("attributes", {}):
                vectors.add(prim["attributes"]["POSITION"])
            for target in prim.get("targets", []) or []:
                if "POSITION" in target:
                    vectors.add(target["POSITION"])
    for skin in doc.get("skins", []):
        if "inverseBindMatrices" in skin:
            matrices.add(skin["inverseBindMatrices"])
    for animation in doc.get("animations", []):
        samplers = animation.get("samplers", [])
        for channel in animation.get("channels", []):
            if channel.get("target", {}).get("path") == "translation" and 0 <= channel.get("sampler", -1) < len(samplers):
                vectors.add(samplers[channel["sampler"]]["output"])
    for a in vectors | matrices:   # bounds follow the values
        entry = doc["accessors"][a]
        for key in ("min", "max"):
            if key in entry and a in vectors:
                entry[key] = [v * scale for v in entry[key]]

    def converted(index):
        values = accessor(index)
        if index in vectors:
            return [tuple(v * scale for v in value) for value in values]
        if index in matrices:
            return [tuple(v * scale if 12 <= k < 15 else v for k, v in enumerate(value)) for value in values]
        return values
    return doc, converted
