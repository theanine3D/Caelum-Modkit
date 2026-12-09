"""Custom characters (Characters tab, New Character wizard): a character file of your own, copied from one on the disc.

A custom character is a disc BML archive (models, their textures and motions in one file) copied under a new file
name. The game never loads it by itself: something has to name it. Today that is a Teaserv concert (the server's
`concert` extension, setting `model`; Teaserv docs/CAELUM_EXT.md), which shows the file's model with one of its motions
in a Caelum-only lobby (pso_ep3_caelum_extension_objects.md). The runtime loads it with the game's own BML loader and
draws both model formats (.gj props, .nj skinned characters).

In the project it is an added file (Project.add_clone) whose stock is its template, with a catalog entry for every
member of the template, so the Characters tab previews, exports and imports its models, textures and motions like a
disc file's; the edits stay with the copy and the template is untouched. The built pack holds the template's file
rebuilt around those edits, under the new name. Creating and removing are single Undo steps.
"""
import re
from pathlib import PurePosixPath

from .formats import FormatError

NAME = re.compile(r"[A-Za-z0-9_]{1,43}")
NAME_MAX = 43          # with ".bml": 47 characters, the runtime's limit for a file name (shared/caelum_ext.h)
GROUP = "custom"
# The template lists of the wizard: the Characters tab's own groups that hold character files.
TEMPLATE_GROUPS = (("npcs", "NPCs and story characters"), ("creatures", "Creatures and bosses"), ("players", "Players"),
                   ("objects", "Objects and scenery"), ("effects", "Effects and markers"), ("unused", "Unused (never loaded)"))


def check_name(project, name):
    """The file name (with .bml) for a typed name, or a FormatError that says what to change."""
    stem = name.strip()
    if stem.lower().endswith(".bml"):
        stem = stem[:-4]
    if not stem:
        raise FormatError("Type a name for the new character file")
    if not NAME.fullmatch(stem):
        raise FormatError(f"Use only letters, digits and _ (no spaces), at most {NAME_MAX} characters. Example: concert_singer")
    path = stem + ".bml"
    folded = path.lower()
    if any(a["depth"] == 0 and PurePosixPath(a["name"]).name.lower() == folded for a in project.report["assets"][:project.disc_count]):
        raise FormatError(f"{path} is already the name of a file of the game. Choose another name.")
    for asset in project.report["assets"][project.disc_count:]:
        if asset["depth"] == 0 and PurePosixPath(asset["name"]).name.lower() == folded and project.new_file_present(asset["id"]):
            raise FormatError(f"{path} already exists in this project. Choose another name.")
    return path


def load(project):
    """[(asset id, file name, template file name)] of the project's custom characters at this point of the history."""
    out = []
    for asset in project.report["assets"][project.disc_count:]:
        if asset.get("clone_root") == asset["id"] and project.new_file_present(asset["id"]):
            template = project.state["new_files"][str(asset["id"])]["template"]
            out.append((asset["id"], asset["name"], project.report["assets"][template]["name"]))
    return out


def outside_motions(report, template_id):
    """[asset id] of the motions the 3D preview plays on the template's models that the game keeps in other files (the
    Booma's in bm_ene_merillia_motion.bml ...): the custom character gets copies of them in its own BML, so it holds
    every motion of the character (Caelum reads a figure's motions from its own file). One per name, none whose name
    the template already has, names that fit a BML entry (32 characters, as the disc's own)."""
    from . import model_motions
    assets = report["assets"]
    kids = [a for a in assets if a.get("parent") == template_id]
    taken = {a["name"].lower() for a in kids}
    out = []
    for model in sorted((a for a in kids if a["kind"] == "Ninja model"), key=lambda a: a["locator"][-1].get("offset", 0)):
        for m in model_motions.motions_for(report, model):
            name = m["name"]
            if m["same_file"] or name.lower() in taken or len(name.encode("latin-1", "replace")) > 32:
                continue
            if type(m["id"]) is not int or assets[m["id"]]["kind"] != "Ninja motion":
                continue   # a motion library entry (PlyMotionData, town motions): not a BML member to copy
            taken.add(name.lower())
            out.append(m["id"])
    return out


def create(project, template_id, name):
    """Add a custom character as one Undo step, with the template's motions from other files copied in. Returns its
    asset id."""
    path = check_name(project, name)
    template = project.report["assets"][template_id]["name"]
    motions = outside_motions(project.report, template_id)
    return project.add_clone(path, template_id, note=f"Custom character from {template}", motions=motions)


def remove(project, asset_id):
    """Remove a custom character (its file and every edit of its members) as one Undo step."""
    if project.clone_root(asset_id) != asset_id or not project.new_file_present(asset_id):
        raise FormatError("That custom character is not in this project")
    removing = {str(asset_id)} | {str(i) for i in project.clone_members(asset_id)}
    changes = {k: v for k, v in project.edits.items() if k not in removing}
    project.change(changes, removing=removing)


def own_bank(bank, file_name):
    """A GVM texture bank with global texture indices of its own. The game keeps one loaded texture per global index
    (shown in game 2026-11-24: a copy with repainted textures and its template, loaded together, both drew the
    textures of whichever was loaded first), so a copy that kept its template's indices would swap textures with
    the template whenever both are in a scene. The new index is fixed by the copy's file name and the old index
    (the same pack builds the same file), in 0x50000000-0x5FFFFFFF, away from the game's own (small numbers) and
    from the scene importer's (0x40000000-0x4FFFFFFF). Models find their textures by position in the bank, never
    by this number."""
    import hashlib, struct
    if bank[:4] != b"GVMH" or len(bank) < 12:
        return bank
    out = bytearray(bank)
    size = struct.unpack_from("<I", bank, 4)[0]
    flags, count = struct.unpack_from(">HH", bank, 8)
    used, mapping = set(), {}

    def renumber(old):
        if old not in mapping:
            digest = hashlib.sha256(file_name.lower().encode("ascii") + struct.pack(">I", old)).digest()
            new = 0x50000000 | (int.from_bytes(digest[:4], "big") & 0x0FFFFFFF)
            while new in used:
                new = 0x50000000 | ((new + 1) & 0x0FFFFFFF)
            used.add(new)
            mapping[old] = new
        return mapping[old]

    if flags & 1:   # the table's index column: u16 id, name (28, flag 8), format (2, flag 4), dimensions (2, flag 2), index (4)
        p = 12
        for _ in range(count):
            p += 2 + (28 if flags & 8 else 0) + (2 if flags & 4 else 0) + (2 if flags & 2 else 0)
            if p + 4 > 8 + size or p + 4 > len(bank):
                raise FormatError("The texture bank's table runs past its header")
            struct.pack_into(">I", out, p, renumber(struct.unpack_from(">I", bank, p)[0]))
            p += 4
    p = 8 + size   # the textures: an optional GBIX / GCIX index chunk before each GVRT
    while p + 8 <= len(bank):
        magic, length = bank[p:p + 4], struct.unpack_from("<I", bank, p + 4)[0]
        if magic in (b"GBIX", b"GCIX") and length >= 4 and p + 12 <= len(bank):
            struct.pack_into(">I", out, p + 8, renumber(struct.unpack_from(">I", bank, p + 8)[0]))
        elif magic not in (b"GVRT", b"GVPL"):
            break   # padding or an unknown chunk: nothing more to renumber
        p += 8 + length
    return bytes(out)


def own_textures(raw, file_name):
    """A custom character's BML with every texture bank renumbered (own_bank). Members are otherwise untouched."""
    from . import bml_archive
    changes = {}
    for index, part, _, _ in bml_archive.layout(raw, step=bml_archive.stock_step(raw))[0]:
        if part == "texture":
            bank = bml_archive.member(raw, index, part)
            renumbered = own_bank(bank, file_name)
            if renumbered != bank:
                changes[(index, part)] = renumbered
    if not changes:
        return raw
    out = bml_archive.rebuild(raw, changes)
    bml_archive.verify(raw, out, changes)
    return out


def contents(report, asset_id):
    """(models, motions, texture banks) a BML holds, from its catalog members."""
    models = motions = banks = 0
    for asset in report["assets"]:
        if asset["parent"] == asset_id:
            models += asset["kind"] == "Ninja model"
            motions += asset["kind"] == "Ninja motion"
            banks += asset["kind"] == "GVM texture bank"
    return models, motions, banks


def readable_names(report, project=None, characters=None):
    """{BML file name (lower case): readable name} for the character files the Modkit can name: the field NPC classes
    and unused NPC models (character_catalog), the story characters' part archives (the NPCs tab's recipes, when they
    are built) and the creature and boss cards' figures (card_models with the card names). Files it cannot name are
    simply absent; a file used by several gets them joined."""
    names = {}

    def add(file_name, label):
        if not file_name or not label:
            return
        key = PurePosixPath(file_name).name.lower()
        have = names.setdefault(key, [])
        if label not in have:
            have.append(label)

    from . import character_catalog
    for row in character_catalog.FIELD_NPCS:
        if row[2] == "bml":
            add(row[3], re.sub(r",? model \d+\)", ")", row[0]).replace(" ()", ""))
    for row in character_catalog.UNUSED_NPCS:
        if row[1] == "bml":
            add(row[2], row[0])
    for record in (characters or {}).get("records", []):   # Sil'fer, Break, ...: the archive their story model comes from
        for part in record.get("parts", {}).values():
            story = part.get("story_model") if isinstance(part, dict) else None
            if story:
                add(story.get("bml"), record.get("name", "").strip())
    for npc in (characters or {}).get("field_npcs", []):
        if npc.get("container"):
            add(npc["container"], re.sub(r",? model \d+\)", ")", npc.get("name", "")))
    try:
        from . import card_models
        cards = card_models.card_names(report, project)
        for key, entry in card_models.data()["creatures"].items():
            label = cards.get(int(key), ("",))[0]
            for file_name in entry["files"]:
                add(file_name, label)
    except Exception:
        pass   # another region's disc or no card table: the files keep their own names
    out = {}
    for key, labels in names.items():
        shown = ", ".join(labels[:4]) + (f" and {len(labels) - 4} more" if len(labels) > 4 else "")
        out[key] = shown
    return out


def templates(report, project=None, characters=None):
    """The disc's character files a custom character can start from:
    [{"id", "file", "name" (readable or ""), "group", "models", "motions", "banks"}], by group then name."""
    from .asset_info import character_group
    from . import game_profiles
    game = game_profiles.game(report)
    named = readable_names(report, project, characters)
    counts = {}
    for asset in report["assets"][:report["assets_count"]]:
        if asset["depth"] == 1 and asset["parent"] is not None:
            c = counts.setdefault(asset["parent"], [0, 0, 0])
            c[0] += asset["kind"] == "Ninja model"
            c[1] += asset["kind"] == "Ninja motion"
            c[2] += asset["kind"] == "GVM texture bank"
    order = {key: n for n, (key, _) in enumerate(TEMPLATE_GROUPS)}
    out = []
    for asset in report["assets"][:report["assets_count"]]:
        if (asset["depth"] != 0 or asset["kind"] != "BML archive" or asset["category"] != "Characters"
                or len(asset["locator"]) != 1 or asset["locator"][0]["op"] != "file"):
            continue
        models, motions, banks = counts.get(asset["id"], (0, 0, 0))
        if not models:
            continue   # nothing to show: a motion-only or texture-only archive
        group = character_group(asset, game)[0]
        if group not in order:
            continue
        file_name = PurePosixPath(asset["name"]).name
        out.append({"id": asset["id"], "file": file_name, "name": named.get(file_name.lower(), ""), "group": group,
                    "models": models, "motions": motions, "banks": banks})
    out.sort(key=lambda t: (order[t["group"]], (t["name"] or "~").lower(), t["file"].lower()))
    return out


def matches(template, query):
    """Whether a template row matches the search box (every word, in the readable name or the file name)."""
    text = (template["name"] + " " + template["file"]).lower()
    return all(word in text for word in query.lower().split())
