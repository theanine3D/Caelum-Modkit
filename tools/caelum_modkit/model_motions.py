"""The motions (.njm) that fit a Ninja model, for the 3D preview's animation picker.

The game keeps a creature's motions in several places, so a model's motions are looked up in this order:
0. the top-level motion file named like the model file, in the same folder: a scene sky (Scene/<stem>s.gj with
   Scene/<stem>s.njm; TSceneSora_Ctor 0x8011F9FC takes the model and its motion from one resource, port/battle/
   battle6a.c, and TSceneSora_Render 0x8011F870 draws the model with it, port/battle/battle1.c);
1. the model's own BML (bm_ene_bulc.bml: re6_bulc.nj with balwait_re6_bulc.njm ...);
2. motions named after the model anywhere: "<action>_<model name>.njm" (walk_abgc01_wola_body.njm for
   abgc01_wola_body.nj, also in its _low archive);
3. the family's motion archive: bm_ene_<family>_motion.bml (its only model is a dummy.nj) when <family> is part of the
   model's or its archive's name (bm_ene_rappy_motion.bml for re3_al_rappy.nj, bm_ene_bringer_motion.bml for
   bm8_darkbringer.nj), or bm_ene_<base>_motion.bml next to bm_ene_<base>_model.bml, or the motion BML the card table
   names for a creature card's model (card_models.creatures: the Hildebears play bm_ene_moja_motion.bml);
4. motions named after a model that shares the last two or more words of this model's name (Booma,
   re8_b_beast_wola_body.nj, and the Dolmolm motions *_abgc01_wola_body.njm: the same "wola_body" skeleton).
A motion is offered only when it decodes and has exactly one node row per animated node of the model (Ninja motions
are applied node by node: Nj_Motion_NodeTransform), so a motion for another skeleton is never shown on this one.
Motion names are listed once (the high and low detail archives hold the same motions).

For a pet (Teaserv pets package) Caelum reads the motions from the pet's own BML file, so a motion found by rules 2-4
in another file has to be copied into the pet's BML first; `same_file` says which ones are already there.
"""
from collections import defaultdict

from . import character_assembly as ca, character_motion as cm, prop_rig
from .catalog import resolve

_INDEX = {}   # id(report) -> (report, index)


def _index(report):
    cached = _INDEX.get(id(report))
    if cached and cached[0] is report and cached[2] == len(report["assets"]):   # a project adds files (custom characters)
        return cached[1]
    assets = report["assets"]
    kids, by_tail, by_path = defaultdict(list), defaultdict(list), defaultdict(list)
    bmls = {}
    for a in assets:
        if a.get("parent") is not None:
            kids[a["parent"]].append(a)
        if a["kind"] == "BML archive":
            bmls[a["name"].lower()] = a
        if a["kind"] == "Ninja motion":
            if a.get("parent") is None and a["name"].lower().endswith(".njm"):   # rule 0: Scene/<stem>s.njm
                by_path[a["name"][:-4].lower().replace("\\", "/")].append(a)
            words = a["name"][:-4].lower().split("_") if a["name"].lower().endswith(".njm") else []
            for i in range(1, len(words)):
                by_tail["_".join(words[i:])].append(a)
    families = []   # (family word, motion archive)
    for name, a in bmls.items():
        if name.startswith("bm_") and name.endswith("_motion.bml"):
            family = name[:-len("_motion.bml")].split("_", 2)[-1]   # bm_ene_rappy_motion.bml -> rappy
            families.append((family, a))
    # The motion BML the game's card table gives a creature's model (card_models.creatures 'motions'): the name rules
    # miss some (bm2f_hildelt.nj in bm_ene_hildelt_model.bml plays bm_ene_moja_motion.bml: no "moja" in either name).
    card_motions = defaultdict(set)
    try:
        from . import card_models
        for row in card_models.creatures(report).values():
            if row.get("model") is not None and row.get("motions") is not None:
                card_motions[row["model"]].add(row["motions"])
    except Exception:
        pass
    # The town NPC motions (PlyMotionNpcTown.cpt) a town class plays with its model (character_catalog field NPCs whose
    # class motion_catalog.town_group knows): the model's own motions, so the player motions do not stand in for them.
    town_models = {}
    try:
        from . import character_catalog, motion_catalog as mc
        town = mc.town_library(report)
        models = {n["model_asset"] for n in character_catalog.build(report)["field_npcs"]
                  if n.get("model_asset") is not None and mc.town_group(n.get("cls")) is not None}
        rows = [{"id": town["library"], "town": m["index"], "name": mc.town_title(m), "rule": 0, "file": mc.TOWN,
                 "same_file": False, "bones": m["bones"]} for m in town["motions"]]
        town_models = {model: rows for model in models}
    except Exception:
        pass
    index = {"kids": kids, "by_tail": by_tail, "by_path": by_path, "bmls": bmls, "families": families, "rows": {},
             "card_motions": card_motions, "town_models": town_models}
    _INDEX.clear()
    _INDEX[id(report)] = (report, index, len(assets))
    return index


def _rows(report, index, motion, project=None):
    """Node rows of a motion (-1 when it does not decode). With a project, its version of the motion (an edited or
    added file is read each time; the disc's are cached)."""
    rows = index["rows"]
    if project is not None and (str(motion["id"]) in project.edits or project.is_new_file(motion["id"])):
        try:
            return len(cm.decode_nmdm(prop_rig._current(report, project, motion["id"]))["rows"])
        except Exception:
            return -1
    if motion["id"] not in rows:
        try:
            rows[motion["id"]] = len(cm.decode_nmdm(resolve(report, motion["id"]))["rows"])
        except Exception:
            rows[motion["id"]] = -1
    return rows[motion["id"]]


# ---- PlyMotionData.rlc on models with the player body's skeleton (2026-11-29) ----
#
# The player motions (motion_catalog: 64 rows, one per body node) move any model whose node tree is the player body's
# (plAbdy00.nj: the same 64 nodes with the same parents): the field NPCs (n_ebw_i_body.nj, the Aides, Scientists, the
# Governor ...), the unused NPC models (rico_body ...) and the player parts. They are a FALLBACK (user 2026-11-29): a
# model gets them (rule 5) only when no other rule finds a motion for it; a model with motions of its own (its BML, a
# motion file, the card table's) keeps those alone for the preview, exports and imports (card 667 m_boss_body.nj). The
# set is the motions a player of class 0 plays (motion_catalog.character_motions: its field slots, the lobby and the
# battle motions every player loads; 260 of the 572 chunks). A member's 'chunk' names the motion in the library ('id'
# is the library asset).

_PLAYER = {}   # id(report) -> (report, player body node tree, [motion rows]) / None


def player_skeleton(report):
    """The player body's node tree (figure_skins.node_tree of plAbdy00.nj), else None."""
    cached = _PLAYER.get(id(report))
    if cached and cached[0] is report:
        return cached[1]
    from . import figure_skins
    body = next((a for a in report["assets"] if a["kind"] == "Ninja model" and a["name"].lower().rsplit("/", 1)[-1] == "plabdy00.nj"), None)
    try:
        tree = figure_skins.node_tree(bytes(resolve(report, body["id"]))) if body is not None else None
    except Exception:
        tree = None
    _PLAYER[id(report)] = (report, tree, None)
    return tree


def fits_player_motions(report, model_data):
    """Whether a model has the player body's node tree, so PlyMotionData motions move it as they move a player."""
    from . import figure_skins
    want = player_skeleton(report)
    if not want:
        return False
    try:
        return figure_skins.node_tree(model_data) == want
    except Exception:
        return False


def player_motions(report):
    """[{'id' (the library), 'chunk', 'name', 'rule': 5, 'file', 'same_file': False}] of the player motions offered on a
    model with the player skeleton (class 0's set), cached per catalog; [] when the disc has no library."""
    player_skeleton(report)
    cached = _PLAYER[id(report)]
    if cached[2] is None:
        from . import motion_catalog as mc
        try:
            catalog = mc.build(report)
            rows = [{"id": catalog["library"], "chunk": c, "name": "PlyMotionData " + mc.action_name(catalog["motions"][c], 0),
                     "rule": 5, "file": mc.LIBRARY, "same_file": False}
                    for c in mc.character_motions(catalog, 0) if not catalog["motions"][c].get("error")]
        except Exception:
            rows = []
        _PLAYER[id(report)] = (report, cached[1], rows)
    return [dict(m) for m in _PLAYER[id(report)][2]]


def decoded_motion(report, project, motion):
    """A motion entry (motions_for / merged_members: 'id' or 'asset', and 'chunk' for a player motion) decoded, as the
    project has it."""
    from . import motion_catalog as mc
    asset = motion.get("asset", motion.get("id"))
    data = prop_rig._current(report, project, asset)
    if motion.get("town") is not None:   # a town NPC motion (the decoded PlyMotionNpcTown.cpt REL holds the four)
        return cm.decode(data, motion["town"])
    if motion.get("chunk") is not None:
        offset, size = mc.directory(data)[motion["chunk"]]
        return cm.decode(mc.decode_chunk(data[offset:offset + size]))
    return cm.decode_nmdm(data)


def animated_nodes(model_data):
    """Nodes a motion moves (all but flag 0x40), or None when the model cannot be read."""
    try:
        return sum(1 for n in ca.node_records(prop_rig.model_payload(model_data)) if not n["flags"] & 0x40)
    except Exception:
        return None


def motions_for(report, model, model_data=None, project=None):
    """[{'id', 'name', 'file' (its BML), 'same_file', 'rule'}] of the motions that fit the model, its own BML's first,
    then by rule and name. With a project, the model and the motions as the project has them (edited, added)."""
    if model["kind"] != "Ninja model":
        return []
    assets = report["assets"]
    index = _index(report)
    if model_data is None:
        model_data = prop_rig._current(report, project, model["id"])
    animated = animated_nodes(model_data)
    if not animated:
        return []
    parent = assets[model["parent"]] if model.get("parent") is not None else None
    stem = model["name"].lower().rsplit("/", 1)[-1].rsplit(".", 1)[0]   # a custom character's member: "<clone>.bml/<name>"
    words = stem.split("_")
    candidates = []   # (rule, motion)
    if parent is None and "." in model["name"]:
        candidates += [(0, a) for a in index["by_path"].get(model["name"].rsplit(".", 1)[0].lower().replace("\\", "/"), [])]
    if parent is not None:
        candidates += [(1, a) for a in index["kids"][parent["id"]] if a["kind"] == "Ninja motion"]
    candidates += [(2, a) for a in index["by_tail"].get(stem, [])]
    archive = parent["name"].lower() if parent is not None else ""
    base = archive[:-4] if archive.endswith(".bml") else archive
    for tail in ("_model", "_low", "_card", "_a"):
        if base.endswith(tail):
            base = base[:-len(tail)]
    named = {base + "_motion.bml"}
    for family, motion_bml in index["families"]:
        if motion_bml["name"].lower() in named or (len(family) >= 3 and (family in stem or family in archive)):
            candidates += [(3, a) for a in index["kids"][motion_bml["id"]] if a["kind"] == "Ninja motion"]
    for motion_bml in sorted(index["card_motions"].get(model["id"], ())):   # the card table's motion file (rule 3 too)
        candidates += [(3, a) for a in index["kids"][motion_bml] if a["kind"] == "Ninja motion"]
    for i in range(1, len(words) - 1):   # tails of two or more words
        candidates += [(4, a) for a in index["by_tail"].get("_".join(words[i:]), [])]
    found = {}
    for rule, motion in candidates:
        key = motion["name"].lower().rsplit("/", 1)[-1]   # a copied motion and its original count once
        if key in found and found[key]["rule"] <= rule:
            continue
        if _rows(report, index, motion, project) != animated:
            continue
        holder = assets[motion["parent"]] if motion.get("parent") is not None else None
        found[key] = {"id": motion["id"], "name": motion["name"], "rule": rule,
                      "file": holder["name"] if holder else "",
                      "same_file": parent is not None and holder is not None and holder["id"] == parent["id"]}
    out = sorted(found.values(), key=lambda m: (not m["same_file"], m["rule"], m["name"].lower()))
    out = [dict(m) for m in index["town_models"].get(model["id"], ()) if m["bones"] >= animated] + out   # a town NPC's
    if not out and animated == len(player_skeleton(report) or ()) and fits_player_motions(report, model_data):
        out = player_motions(report)   # rule 5, only when nothing else fits (see above)
    return out


def frame_count(report, motion_id, data=None):
    return cm.decode_nmdm(data if data is not None else resolve(report, motion_id))["frames"]


def animated_mesh(model_data, banks, positional, motion_data, orient=False, max_samples=None):
    """The preview mesh at frame 0 of the motion, with every sampled frame's vertices in mesh["animation"]
    ({'frames': [array('f') x, y, z per vertex], 'motion_frames', 'step'}; OrbitView plays it). Faces, UVs and textures
    are frame 0's: a node motion moves vertices, it does not change which faces exist."""
    from array import array
    from . import model_export
    from .formats import FormatError
    payload = prop_rig.model_payload(model_data)
    motion = motion_data if isinstance(motion_data, dict) else cm.decode_nmdm(motion_data)   # (a decoded player motion)
    frames = max(1, motion["frames"])
    first = prop_rig.rest_groups(payload, orient=orient, motion=motion, frame=0)
    groups, images, _ = model_export.textured(model_data, banks, positional, groups=first)
    mesh = model_export.preview_mesh(groups, images)
    # small models get more samples: 300 for up to about 500 vertices, so a long motion (the 600 frames of the lobby
    # pumpkin) does not play in jumps
    if max_samples is None:
        max_samples = max(120, min(300, 150000 // max(1, len(mesh["vertices"]))))
    step = max(1, -(-frames // max_samples))
    samples = []
    for frame in range(0, frames, step):
        posed = mesh if frame == 0 else model_export.preview_mesh(
            prop_rig.rest_groups(payload, orient=orient, motion=motion, frame=frame), images)
        if len(posed["vertices"]) != len(mesh["vertices"]):
            raise FormatError("the motion changes the model's geometry")
        samples.append(array("f", (c for v in posed["vertices"] for c in v)))
    mesh["animation"] = {"frames": samples, "motion_frames": frames, "step": step}
    return mesh


# ---- GLB export and import with every previewable motion ----
#
# What the 3D preview plays, the GLB carries: every export of a Ninja model (Export glTF…, the Characters tab's parts,
# Export Creature glTF…, the NPCs tab, animated props) includes the motions motions_for finds, as animations named
# "Motion #<index> <motion>" with the source in their extras ({'library': 'bml', 'member': asset id, 'index'}). The
# imports write an edited animation back into the motion file it came from, wherever that is (its own BML or another
# archive): character_import.motion_edits with these motion members.

def merged_members(report, model, base=(), project=None):
    """[{'index', 'asset', 'name'}]: the route's own motion members first (their indices kept), then every other motion
    that fits the model (motions_for), with the next indices; a motion is listed once (by asset or name)."""
    out = [dict(m) for m in base]
    own = bool(out)   # the route's own motions (a creature's card motion file): no player-motion fallback then
    ids = {(m["asset"], m.get("chunk"), m.get("town")) for m in out}
    names = {report["assets"][m["asset"]]["name"].lower() for m in out if m.get("chunk") is None and m.get("town") is None}
    index = max((m["index"] for m in out), default=-1) + 1
    for m in motions_for(report, model, project=project):
        if own and m.get("chunk") is not None:   # the player motions are a fallback: never after motions of its own
            continue
        if (m["id"], m.get("chunk"), m.get("town")) in ids or (m.get("chunk") is None and m.get("town") is None and m["name"].lower() in names):
            continue
        out.append({"index": index, "asset": m["id"], "name": m["name"],
                    **{k: m[k] for k in ("chunk", "town") if m.get(k) is not None}})
        index += 1
    return out


def animation_name(member):
    if member.get("chunk") is not None:   # "PlyMotionData #012 lobby slot 3 ...": motion_import.NAME reads the chunk back
        return member["name"][:63]
    if member.get("town") is not None:    # as the NPCs tab names them (motion_import.TOWN_NAME reads it back)
        return member["name"].replace("Town NPC motion #", "Town #")[:63]
    return f"Motion #{member['index']} {member['name'].rsplit('.', 1)[0]}"[:63]


def export_entries(report, project, members):
    """character_gltf.export motions for these members, as the project has them (motions that do not decode are left
    out: quaternion keys and other layouts the writer does not take)."""
    from .formats import FormatError
    import hashlib
    from . import motion_catalog as mc
    out = []
    for m in members:
        try:
            data = (project.object(project.edits[str(m["asset"])]) if project is not None and str(m["asset"]) in project.edits
                    else resolve(report, m["asset"]))
            if m.get("town") is not None:    # a town NPC motion: its source names the motion ('town' on import)
                motion = cm.decode(data, m["town"])
                source = {"library": mc.TOWN, "index": m["town"]}
            elif m.get("chunk") is not None:   # a PlyMotionData motion: its source names the chunk ('rlc' on import)
                offset, size = mc.directory(data)[m["chunk"]];raw = data[offset:offset + size]
                motion = cm.decode(mc.decode_chunk(raw))
                source = {"library": mc.LIBRARY, "chunk": m["chunk"], "sha256": hashlib.sha256(raw).hexdigest()}
            else:
                motion = cm.decode_nmdm(data)
                source = {"library": "bml", "member": m["asset"], "index": m["index"]}
        except (FormatError, ValueError, KeyError, IndexError):
            continue
        out.append({"name": animation_name(m), "motion": motion, "source": source})
    return out


def model_entry(report, model, members=None):
    """A Ninja chunk model (.nj) as the one-part entry character_catalog.npc_assembly / character_import read, with its
    first paired texture bank bound by position (the preview's candidate_banks) and its motion members."""
    from . import model_export
    assets = report["assets"]
    parent = assets[model["parent"]] if model.get("parent") is not None else None
    banks, _ = model_export.candidate_banks(assets, model)
    bank = banks[0] if banks else None
    container = parent["name"] if parent is not None else None
    return {"name": model["name"], "cls": "model:" + (container + "/" if container else "") + model["name"],
            "kind": "bml" if container else "nj", "model_asset": model["id"], "model_name": model["name"],
            "container": container, "texture_asset": bank["id"] if bank else None, "texture_name": bank["name"] if bank else None,
            "evidence": "Export glTF… (model_motions)", "binding": "positional",
            "model_ordinal": model["locator"][-1].get("ordinal", 0) if container else 0, "unused": False,
            "motion_members": members if members is not None else merged_members(report, model)}


def is_gx(model):
    return model["name"].lower().endswith(".gj")


def prop_row(report, model, row=None, project=None):
    """A GX model as the prop row prop_rig works on (the Props tab's row when it has one), with every fitting motion."""
    row = dict(row) if row else {"model": model["id"], "file": model["parent"] if model.get("parent") is not None else model["id"]}
    base = [{"index": 0, "asset": row["motion"], "name": report["assets"][row["motion"]]["name"]}] if row.get("motion") is not None else []
    row["motion_members"] = merged_members(report, model, base, project)
    return row


def export_glb(report, project, model, title="", row=None):
    """(GLB, info) of a model on its skeleton with every fitting motion: a GX model on its node skeleton in metres as
    the Props tab exports it (prop_rig), a chunk model skinned to its nodes as an NPC (npc_assembly)."""
    from . import character_assembly as ca, character_catalog as cc, character_gltf, prop_rig
    if is_gx(model):
        return prop_rig.export(report, project, prop_row(report, model, row, project), title)
    entry = model_entry(report, model)
    edits = ca.npc_project_overrides(report, project, entry) if project is not None else {}
    with ca.baseline(edits):
        glb, info = character_gltf.export(cc.npc_assembly(report, entry), report,
                                          motions=export_entries(report, project, entry["motion_members"]) or None, orient=True)
    if edits:
        info["project_edits"] = len(edits)
    return glb, info


def plan_import(report, project, model, glb, row=None):
    """Edited animations of a GLB exported with export_glb -> their motion files: {'kind': 'model_motions', 'files',
    'rows', 'refusals', 'animations', 'title'} (apply_import writes them as one Undo step)."""
    from . import character_assembly as ca, character_catalog as cc, character_import as ci, motion_import as mi, prop_rig
    if is_gx(model):
        prepared = prop_rig.plan_motions(report, prop_row(report, model, row, project), glb, project)
        prepared["kind"] = "model_motions"
        return prepared
    entry = model_entry(report, model)
    gltf, accessor, _ = ci.parse_glb(glb, game_units=True)
    found = len(mi.file_animations(gltf, accessor))
    edits = {}
    if project is not None:
        for asset_id in [m["asset"] for m in entry["motion_members"]] + [entry["model_asset"], entry["texture_asset"]]:
            if asset_id is not None and str(asset_id) in project.edits:
                edits[asset_id] = project.object(project.edits[str(asset_id)])
    with ca.baseline(edits):
        files, rows, refusals = ci.motion_edits(report, entry, cc.npc_assembly(report, entry), gltf, accessor, kind="fld")
    files = files if isinstance(files, list) else ([files] if files else [])
    return {"kind": "model_motions", "files": files, "rows": rows, "refusals": refusals, "animations": found,
            "title": model["name"]}


def apply_import(project, prepared):
    from .formats import FormatError
    if prepared["refusals"]:
        raise FormatError("Some animations cannot be written: " + "; ".join(prepared["refusals"][:4]))
    if not prepared["files"]:
        raise FormatError("No edited animations in this file")
    project.import_model_files([(f["asset"], f["data"]) for f in prepared["files"]])
    return len(prepared["files"])
