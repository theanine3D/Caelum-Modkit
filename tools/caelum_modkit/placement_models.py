"""Export Placements GLB, "Meshes + Textures": each placement drawn with the model the game spawns for it.

A placement's model, as the rest of the Modkit already links them:
- NPC sets: the field NPC entry npc_links.entry_for picks (class from the area table, hero / dark side, model number
  from Angle X), exported like the NPCs tab does (character_catalog.npc_assembly + character_gltf, rest pose);
- object sets: the Props tab's model for the class (props.catalog rows, (area, type id)), with its texture bank,
  exported like Export glTF… does (model_export). Episode I&II classes draw the catalog's parts (props_ep12.json: a
  warp is its base and its beam; checked against pso-decomp by tools/make_props_ep12_decomp.py), each model a child
  of the placement; a class that picks its model from its set data (a lazer fence's length, a Lobby decoration's
  number) draws the one the record picks.
Placements with no known model (story characters placed by scripts, Episode I&II enemies and NPCs, object types
whose code names no prop file) keep their arrow, and the export says how many.

Building: each model's GLB is added once (buffers, accessors, images, textures, materials, meshes) and its node tree
is copied under every placement that uses it (skinned models get a skin per copy). A placement is a node with the
arrow's custom properties and transform; its model's nodes are its children, marked "caelum_placement_model" with
their rest transform, so Import Placements GLB reads the placement node alone (and notes a model moved inside it)."""
import copy
import json
import struct

from .formats import FormatError


def _split(glb):
    n = struct.unpack_from("<I", glb, 12)[0]
    doc = json.loads(glb[20:20 + n])
    rest = glb[20 + n:]
    blob = b""
    if len(rest) >= 8 and rest[4:8] == b"BIN\0":
        size = struct.unpack_from("<I", rest, 0)[0]
        blob = rest[8:8 + size]
    return doc, blob


class Builder:
    """Appends model GLBs into one glTF document (doc, blob)."""

    def __init__(self, doc, blob):
        self.doc, self.blob = doc, bytearray(blob)
        self.templates = {}

    def template(self, key, glb):
        """Add a model GLB once; returns its template {'nodes', 'roots', 'skins'} (node / skin indices relative)."""
        if key in self.templates:
            return self.templates[key]
        src, blob = _split(glb)
        doc = self.doc
        while len(self.blob) % 4:
            self.blob.append(0)
        base_bytes = len(self.blob)
        self.blob += blob
        def extend(name, items):
            target = doc.setdefault(name, [])
            start = len(target)
            target.extend(items)
            return start
        views = [dict(v, buffer=0, byteOffset=v.get("byteOffset", 0) + base_bytes) for v in src.get("bufferViews", [])]
        view_base = extend("bufferViews", views)
        accessors = []
        for a in src.get("accessors", []):
            a = copy.deepcopy(a)
            if "bufferView" in a:
                a["bufferView"] += view_base
            accessors.append(a)
        acc_base = extend("accessors", accessors)
        images = [dict(i, bufferView=i["bufferView"] + view_base) if "bufferView" in i else dict(i) for i in src.get("images", [])]
        image_base = extend("images", images)
        sampler_base = extend("samplers", [dict(s) for s in src.get("samplers", [])])
        textures = []
        for t in src.get("textures", []):
            t = dict(t)
            if "source" in t:
                t["source"] += image_base
            if "sampler" in t:
                t["sampler"] += sampler_base
            textures.append(t)
        texture_base = extend("textures", textures)

        def retexture(value):
            if isinstance(value, dict):
                return {k: (v + texture_base if k == "index" and isinstance(v, int) else retexture(v)) for k, v in value.items()}
            if isinstance(value, list):
                return [retexture(v) for v in value]
            return value
        material_base = extend("materials", [retexture(copy.deepcopy(m)) for m in src.get("materials", [])])
        meshes = []
        for m in src.get("meshes", []):
            m = copy.deepcopy(m)
            for p in m.get("primitives", []):
                p["attributes"] = {k: v + acc_base for k, v in p.get("attributes", {}).items()}
                if "indices" in p:
                    p["indices"] += acc_base
                if "material" in p:
                    p["material"] += material_base
                if "targets" in p:
                    p["targets"] = [{k: v + acc_base for k, v in t.items()} for t in p["targets"]]
            meshes.append(m)
        mesh_base = extend("meshes", meshes)
        for name in src.get("extensionsUsed", []):
            if name not in doc.setdefault("extensionsUsed", []):
                doc["extensionsUsed"].append(name)
        nodes = []
        for n in src.get("nodes", []):
            n = copy.deepcopy(n)
            if "mesh" in n:
                n["mesh"] += mesh_base
            n.pop("extras", None)   # the model's own provenance is not this file's
            n.pop("extensions", None)
            nodes.append(n)
        skins = []
        for s in src.get("skins", []):
            s = copy.deepcopy(s)
            if "inverseBindMatrices" in s:
                s["inverseBindMatrices"] += acc_base
            skins.append(s)
        scene = src.get("scenes", [{}])[src.get("scene", 0)]
        template = {"nodes": nodes, "roots": list(scene.get("nodes", [])), "skins": skins}
        self.templates[key] = template
        return template

    def instance(self, template, label):
        """Copy a template's node tree into the document; returns its root node indices."""
        doc = self.doc
        nodes = doc.setdefault("nodes", [])
        skins = doc.setdefault("skins", [])
        base = len(nodes)
        skin_base = len(skins)
        for s in template["skins"]:
            s = copy.deepcopy(s)
            s["joints"] = [j + base for j in s["joints"]]
            if "skeleton" in s:
                s["skeleton"] += base
            skins.append(s)
        for n in template["nodes"]:
            n = copy.deepcopy(n)
            if "children" in n:
                n["children"] = [c + base for c in n["children"]]
            if "skin" in n:
                n["skin"] += skin_base
            if n.get("name"):
                n["name"] = f"{label} · {n['name']}"
            nodes.append(n)
        roots = [r + base for r in template["roots"]]
        for r in roots:
            node = nodes[r]
            rest = {k: node[k] for k in ("matrix", "translation", "rotation", "scale") if k in node}
            node["extras"] = {"caelum_placement_model": {"rest": rest, "note": "Part of its placement's model: move the "
                              "placement object above it (the arrow's custom properties are there); this node is not read."}}
        return roots


# The Card City door / closed door / map warp classes (area 0) all load the whole bm_obj_card_city.bml (props.json:
# PSO3_TBinModel_LoadCardCityGvm 800B8A68), so the catalog links each of them to all 22 of its models. Each class's
# create function passes its variant (li r6, N) to the constructor, which keeps it in the object, and the draw picks
# the model with it: TObjCardCityDoor_Ctor 800B90D4 (+0xBC) -> GetModelIndex 800B8E5C, table 0x803EC6D0 {model,
# motion}; TObjCardCityDoor_Closed_Ctor 800B8D60 (+0xAC) -> Closed_GetModelIndex 800B8ACC, u32 table 0x803EC70C;
# TObjCardCityMapWarp_Ctor 800B9A24 (+0xAC) -> GetVariantField0 800B972C, table 0x803EC7E4 (ports
# render/fieldobj.c port_drwc_800B8AE4 / 800B8E74 / 800B9744). The index counts the file's models in member order.
# Resolved from the PAL DOL, 2026-11-26 (type: model member).
CARD_CITY_MODELS = {
    0x2D3: "a_ci_obj_hwape.gj", 0x2D9: "a_ci_obj_dwape.gj", 0x2E3: "a_ci_obj_lwape.gj",          # Map Warp variants 0, 1, 2
    0x2D4: "a_ci_obj_ydoor.gj", 0x2D5: "a_ci_obj_bdoor.gj", 0x2D8: "a_ci_obj_adoor.gj",          # Door variants 0, 1, 2
    0x2DF: "a_ci_obj_ldoor.gj", 0x2E0: "a_ci_obj_sdoor.gj",                                      # Door variants 3, 4
    0x2DC: "a_ci_obj1_ydoor_cl.gj", 0x2DD: "a_ci_obj_bdoor_cl.gj", 0x2DE: "a_ci_obj_adoor_cl.gj",  # Closed variants 0, 1, 2
    0x2E1: "a_ci_obj_ldoor_cl.gj", 0x2E2: "a_ci_obj_sdoor_cl.gj",                                # Closed variants 3, 4
}


LOBBY_CARD_CITY = (0x2D3, 0x2D9, 0x2E3)   # Card City Map Warp Variant 0 / 1 / 2: also lobby types with Caelum


def _picked_model(report, cls, ids):
    """The model asset id the class's code picks among the catalog's ids (CARD_CITY_MODELS), else None."""
    if str(cls[0]) not in ("0", "15") or cls[1] not in CARD_CITY_MODELS:
        return None
    want = CARD_CITY_MODELS[cls[1]]
    return next((i for i in ids if report["assets"][i]["name"].rsplit("/", 1)[-1] == want), None)


class Models:
    """Which model each placement draws, and its GLB (built once per model)."""

    def __init__(self, report, project, set_name, kind):
        from . import quest_sets as qs
        self.report, self.project, self.set_name, self.kind = report, project, set_name, kind
        self.qs = qs
        self.field_npcs = self.prop_rows = None
        self.prop_by_model, self.prop_picks = {}, {}
        self.glbs = {}

    def _npcs(self):
        if self.field_npcs is None:
            from . import character_catalog, game_profiles
            try:
                self.field_npcs = character_catalog.build(self.report)["field_npcs"] if game_profiles.has_tables(self.report, "character_tables") else []
            except FormatError:
                self.field_npcs = []
        return self.field_npcs

    def _props(self):
        """{(area, type id): [model asset ids]}: the catalog's parts (Episode I&II), the model the class's code picks
        (CARD_CITY_MODELS), else the class's first row. self.prop_all: every model the catalog links to the class."""
        if self.prop_rows is None:
            from . import props
            self.prop_rows, self.prop_by_model, self.prop_all = {}, {}, {}
            try:
                catalog = props.catalog(self.report, self.project)
                self.prop_by_model = catalog["rows"]
                self.prop_picks = {tuple(cls): pick for cls, pick in catalog.get("picks", {}).items()}
                for cls, ids in catalog.get("parts", {}).items():
                    if ids:
                        self.prop_rows[tuple(cls)] = list(ids)
                for row in catalog["rows"].values():
                    for cls in row.get("classes", []):
                        self.prop_all.setdefault(tuple(cls), []).append(row["model"])
                for cls, ids in self.prop_all.items():
                    picked = _picked_model(self.report, cls, ids)
                    if picked is not None:
                        self.prop_rows[cls] = [picked]
                    else:
                        self.prop_rows.setdefault(cls, [ids[0]])
                # Caelum lobbies (area 15) take the Card City Map Warp pads too (runtime lobby_warps.h loads the
                # city's archive for them): the same models as in the city
                for t in LOBBY_CARD_CITY:
                    city = ("0", t)
                    if city in self.prop_rows:
                        self.prop_rows[("15", t)] = list(self.prop_rows[city])
                        self.prop_all[("15", t)] = list(self.prop_all.get(city, []))
            except FormatError:
                pass
        return self.prop_rows

    def describe(self, area, record):
        """The model a placement draws, for the Placements window: {'tab': 'Props' / 'NPCs', 'target': model asset id /
        field NPC index (Props tab go_to_prop / NPCs tab open_npc), 'file': the disc file, 'models': [model names],
        'exact': True when these are the models it draws, False when it is one of them (the class picks at random or
        by data the Modkit does not read)}, or None when the Modkit does not know its model."""
        qs = self.qs
        if self.kind == qs.NPC:
            key = self.key_for(area, record)
            if key is None:
                return None
            entry = self._npcs()[key[1]]
            container = entry.get("container")
            return {"tab": "NPCs", "target": key[1], "file": container or entry["model_name"],
                    "models": [entry["model_name"]], "exact": True}
        self._props()
        cls = (area, record["type"])
        parts = self._prop_ids(cls, record)
        if not parts:
            return None
        every = self.prop_all.get(cls, [])
        exact = cls in self.prop_picks or len(every) <= 1 or len(parts) > 1 or _picked_model(self.report, cls, every) is not None
        shown = parts if exact else every
        assets = self.report["assets"]
        files = []
        for model in shown:
            row = self.prop_by_model.get(model) or {}
            name = assets[row["file"]]["name"] if row.get("file") is not None else assets[model]["name"]
            if name not in files:
                files.append(name)
        return {"tab": "Props", "target": shown[0], "file": ", ".join(files),
                "models": [assets[m]["name"].rsplit("/", 1)[-1] for m in shown], "exact": exact}

    def _prop_ids(self, cls, record):
        """The model asset ids a placement of the class draws: the choice its record picks (props_ep12.json "pick",
        props.pick_value; an empty choice draws nothing), else the class's parts."""
        if cls in self.prop_picks:
            from . import props
            rule, choices = self.prop_picks[cls]
            key = props.pick_value(rule, record)
            if key in choices:
                return list(choices[key])
        return self.prop_rows.get(cls)

    @staticmethod
    def parts(key):
        """The single-model keys a placement key draws (('parts', ids) is several props at the placement)."""
        return [("prop", i) for i in key[1]] if key[0] == "parts" else [key]

    def key_for(self, area, record):
        """('npc', field NPC index) / ('prop', model asset id) / ('parts', (model asset ids)) / None."""
        qs = self.qs
        if self.kind == qs.NPC:
            from . import npc_links
            cls = qs.class_of(qs.NPC, area, record["type"])
            if not cls:
                return None
            side = npc_links.side_of(self.set_name)
            index = npc_links.entry_for(self._npcs(), cls, side, npc_links.model_number(cls, side, record["angle"][0]))
            return None if index is None else ("npc", index)
        self._props()
        ids = self._prop_ids((area, record["type"]), record)
        if not ids:
            return None
        return ("prop", ids[0]) if len(ids) == 1 else ("parts", tuple(ids))

    def glb(self, key):
        if key not in self.glbs:
            from .scene_import import Reader
            reader = Reader(self.report, self.project)
            if key[0] == "npc":
                from . import character_assembly, character_catalog, character_gltf
                entry = self._npcs()[key[1]]
                edits = character_assembly.npc_project_overrides(self.report, self.project, entry) if self.project else {}
                with character_assembly.baseline(edits):
                    glb, _ = character_gltf.export(character_catalog.npc_assembly(self.report, entry), self.report)
            else:
                from . import model_export
                self._props()
                row = self.prop_by_model[key[1]]
                asset = self.report["assets"][row["model"]]
                sources = [(self.report["assets"][row["bank"]]["name"], reader.read(row["bank"]))] if row.get("bank") is not None else []
                glb, _ = model_export.export(reader.read(row["model"]), asset["name"].rsplit(".", 1)[0], sources,
                                             row.get("positional", True))
            self.glbs[key] = glb
        return self.glbs[key]
