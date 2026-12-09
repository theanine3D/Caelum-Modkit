"""Characters tab: a part file (pl?bdy00.nj, pl?hai01.nj, a member of pl?nj.bml ...) exported for Blender and imported
back (Episode III and Episode I&II).

A part is exported the way a field NPC is (character_catalog.npc_assembly: one model, its native nodes as joints, the
motion traversal's rest pose) by character_gltf, so the file carries the same provenance as a character export: the
appearance names this part ("part:<container>/<file>") and the part's source asset and hash. The import is
character_import's: positions, normals, UVs and vertex colours of the same topology are written back into the part
file as a whole-file edit (native file override), checked by reading the rebuilt file back. A part's textures come from
the appearance that wears it (pl?tex.afs), so the part file alone exports untextured; texture edits go through the
Textures tab or a whole character (NPCs tab).

The same Import glTF... also takes a whole character exported from the NPCs tab: the file names its character, and
character_import routes it there (character_catalog.build gives the named characters)."""
import struct

from .formats import FormatError

PREFIX = "part:"


def is_part(report, asset):
    """A Ninja chunk model in the Characters tab (a root .nj file or a BML member)."""
    if asset.get("kind") != "Ninja model" or asset.get("category") != "Characters":
        return False
    steps = asset.get("locator") or []
    if asset["depth"] == 0:
        return len(steps) == 1 and steps[0].get("op") == "file" and asset["name"].lower().endswith(".nj")
    if (asset["depth"] == 1 and [s.get("op") for s in steps] == ["file", "slice"] and asset.get("parent") is not None
            and report["assets"][asset["parent"]]["name"].lower() == "plzsmpnj.afs"):
        return True   # a proportion shape of plZsmpnj.afs (Episode III): a chunk model member, the AFS rebuilt around it
    # .nj: Ninja chunk models (NJCM, after an NJTL texture list when the member has one); .gj GX models are not parts
    return steps[-1].get("op") == "bml" and steps[-1].get("part") == "model" and asset["name"].lower().endswith(".nj")


def entry(report, asset):
    """The one-part pseudo field-NPC entry npc_assembly / character_import work on."""
    if not is_part(report, asset):
        raise FormatError("Select a character part model (a .nj file or a model inside a character BML)")
    container = report["assets"][asset["parent"]]["name"] if asset["parent"] is not None else None
    return {"name": asset["name"], "cls": PREFIX + (container + "/" if container else "") + asset["name"],
            "kind": "bml" if container else "nj", "model_asset": asset["id"], "model_name": asset["name"],
            "container": container, "texture_asset": None, "texture_name": None,
            "evidence": "Characters tab part file (character_parts)", "binding": "positional",
            "model_ordinal": asset["locator"][-1].get("ordinal", 0) if container else 0, "unused": False,
            # the motions the 3D preview plays on this part: exported as animations, written back on import
            "motion_members": _members(report, asset)}


def _members(report, asset):
    from . import model_motions
    try:
        return model_motions.merged_members(report, asset)
    except Exception:
        return []


def export(report, project, asset, motions=True):
    """(GLB, info) of the part as the project has it; with motions, every motion the 3D preview plays on it."""
    from . import character_assembly, character_catalog, character_gltf
    part = entry(report, asset)
    edits = character_assembly.npc_project_overrides(report, project, part) if project is not None else {}
    with character_assembly.baseline(edits):
        from . import model_motions
        moves = model_motions.export_entries(report, project, part["motion_members"]) or None if motions else None
        glb, info = character_gltf.export(character_catalog.npc_assembly(report, part), report, motions=moves)
    if edits:
        info["project_edits"] = len(edits)
    return glb, info


def characters_for(report, glb):
    """The character list character_import routes a file with: the part the file names (from its provenance), plus
    the named characters when the disc's recipes can be built (whole-character files, and "also changes" lists)."""
    from . import character_catalog, character_import, game_profiles
    try:
        gltf = character_import.parse_glb(glb, game_units=True)[0]
    except (ValueError, KeyError, IndexError, struct.error) as error:
        raise FormatError(f"Not a readable binary glTF (.glb) file: {error}")
    extras = character_import.provenance(gltf) or {}
    appearance = extras.get("appearance") or {}
    records, fields = [], []
    if game_profiles.has_tables(report, "character_tables"):
        try:
            catalog = character_catalog.build(report)
            records, fields = catalog["records"], catalog["field_npcs"]
        except FormatError:
            if "table" in appearance:
                raise
    elif game_profiles.is_ep12(report):
        fields = character_catalog.ep12_field_npcs(report)
    parts = []
    cls = appearance.get("class") or ""
    if cls.startswith(PREFIX):
        name, container = appearance.get("model"), appearance.get("container")
        found = [a for a in report["assets"] if a["name"] == name and is_part(report, a)
                 and (report["assets"][a["parent"]]["name"] if a["parent"] is not None else None) == container]
        if len(found) != 1:
            raise FormatError(f"The part this glTF names ({cls[len(PREFIX):]}) is not on this disc")
        parts.append(entry(report, found[0]))
    elif not appearance:
        raise FormatError("This glTF is not a Characters tab part or a character export of this disc (no Caelum "
                          "Modkit provenance; export from Blender with Custom Properties on)")
    else:
        parts = fields   # a named character or an NPC model exported from the NPCs tab
    return {"records": records, "field_npcs": parts}


def plan(report, project, glb, animations=False):
    """What importing a part (or whole character) glTF changes; character_import.plan's result."""
    from . import character_import
    return character_import.plan(report, characters_for(report, glb), glb, None, project, animations=animations)
