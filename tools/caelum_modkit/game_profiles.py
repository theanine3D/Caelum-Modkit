"""Which game a disc is (Episode III or Episode I&II), which build of it, and what the Modkit offers for it.

Episode III discs (game ID GPS) get every tab and tool. Episode I&II discs (game ID GPO: GPOP8P, GPOE8P, GPOJ8P,
Plus included) open in a limited mode (pso_ep3_caelum_modkit_ep12.md): the tabs in EP12_TABS stay on, every
Episode III tool is off. Plus and non-Plus discs share their disc IDs, so a build is known by the header revision
byte and the SHA-256 of its PsoV3.dol (game_profiles.json). An Episode I&II build that is not in the file opens as
"unverified": its file-format features work; features that need the build's own executable tables stay off.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .formats import FormatError

GAMES = {"GPS": "ep3", "GPO": "ep12"}
GAME_NAMES = {"ep3": "PSO Episode III", "ep12": "PSO Episode I&II"}

# Tabs open on an Episode I&II disc (gui.CATEGORIES names). Files and Audit are read-only utilities.
EP12_TABS = frozenset({"Scenes", "Characters", "NPCs", "Props", "Textures", "Audio", "Quests", "Files", "Audit"})

# Episode III tools that stay off on Episode I&II discs: tab tools (toolbar buttons), Project / File menu entries,
# the Files tab's Batch Export menu stays: its Export All Textures works on both games; its card art and music entries
# (Episode III tables) are off on an Episode I&II disc (EP3_ONLY_BATCH).
EP3_ONLY_TOOLS = frozenset({"Stages…", "New Scene…", "New City…", "New Lobby…", "New Card…", "New NPC…", "New Character…", "Edit Jukebox…", "New Music…",
                            "Edit COM Decks…", "New Quest…", "New Free Battle Quest…", "Story Graph…", "Flags…"})
EP3_ONLY_BATCH = frozenset({"Export All Card Artwork", "Export All Music Tracks"})
EP3_ONLY_MENU = frozenset({"Modpack Settings…", "Build Modpack…", "Savefile Tools…", "Import from Modpack...", "Convert Plus Mod…"})
# Entries only an Episode I&II project has: its output is a changed-files folder (changed_files.py).
EP12_ONLY_MENU = frozenset({"Build Changed Files…"})

# Asset actions (gui.Modkit.actions names) that read Episode III tables or formats: the music actions need the music
# map; the rest belong to tabs that are off anyway. Placements use the Episode I&II type tables (quest_types_ep12.json,
# phase 4).
EP3_ONLY_ACTIONS = frozenset({
    "Preview Spawn Area", "View Chapter…",
    "Choose Track…", "Restore Track Choice", "Add Track…", "Fill Slot…", "Edit Sound Effects…",
    "Export Creature glTF…", "Import Creature GLB…", "Import Item glTF…", "Import Model GLB…",
    "Replace Item Model with GLB…",
    "Edit Card Stats…", "Edit Card Text…", "Edit This Card's Text…", "Import Card Art PNG…", "Restore Card Art",
    "Export Card Art PNG…", "Edit UI Text…", "Edit Dice/Status Text…", "Edit Shop Text…", "Edit AI…",
    "Edit Particles…", "Edit Map…", "Export Pictures…", "Import Pictures…", "Edit Download Quest…", "Export Download Quest…", "Edit Episode Text…"})

# Data features that read Episode III executable tables (character_catalog, music map, card tables, ...).
# On Episode I&II they need the build's own table rows, which phases 4 and 7 add (empty for now).
TABLE_FEATURES = frozenset({"character_tables", "motion_sets", "music_map", "quest_types", "quest_opcodes"})
# Tables an unverified Episode I&II build gets by searching its PsoV3.dol (ep12_tables, phase 8).
LOCATABLE = frozenset({"character_tables", "motion_sets"})

_PROFILES = Path(__file__).with_name("game_profiles.json")


def game_of(identity):
    """'ep3' or 'ep12' from a disc identity (or a disc ID string); None for any other game."""
    disc_id = identity if isinstance(identity, str) else (identity or {}).get("disc_id", "")
    return GAMES.get(disc_id[:3])


def game(report):
    """The game of an open report. Reports saved before Episode I&II support carry no 'game' and are Episode III."""
    identity = (report or {}).get("identity") or {}
    return identity.get("game") or game_of(identity) or "ep3"


def is_ep12(report):
    return game(report) == "ep12"


def builds():
    """The known builds (game_profiles.json 'builds')."""
    return json.loads(_PROFILES.read_text(encoding="utf-8"))["builds"]


def build_for(disc_id, revision, dol_sha256):
    """The known build matching a disc, else None (unverified)."""
    for row in builds():
        if row["disc_id"] == disc_id and row["revision"] == revision and row["dol_sha256"] == dol_sha256:
            return row
    return None


def dol_sha256(files, read):
    """SHA-256 of the FST's PsoV3.dol (files: Disc.files rows; read(offset, size)); None when the disc has none."""
    entry = next((f for f in files if f["path"].casefold() == "psov3.dol"), None)
    if entry is None:
        return None
    return hashlib.sha256(read(entry["offset"], entry["size"])).hexdigest()


def describe(identity):
    """{'game', 'build', 'label', 'plus', 'verified'} for a disc identity (Disc.identity)."""
    name = game_of(identity)
    row = build_for(identity.get("disc_id"), identity.get("revision"), identity.get("dol_sha256")) if name == "ep12" else None
    if name == "ep12":
        label = row["label"] if row else f"unknown Episode I&II build ({identity.get('disc_id')} rev {identity.get('revision')})"
    else:
        label = GAME_NAMES.get(name, "unknown game")
    return {"game": name, "build": row["id"] if row else None, "label": label,
            "plus": bool(row and row.get("plus")), "verified": name == "ep3" or row is not None}


def tab_enabled(report, tab):
    return not is_ep12(report) or tab in EP12_TABS


def tool_enabled(report, label):
    return not is_ep12(report) or label not in EP3_ONLY_TOOLS


def menu_enabled(report, label):
    if label in EP12_ONLY_MENU:
        return is_ep12(report)
    return not is_ep12(report) or label not in EP3_ONLY_MENU


def action_enabled(report, name):
    return not is_ep12(report) or name not in EP3_ONLY_ACTIONS


# MCP tools (mcp_tools.TOOLS) that work on Episode III data only: cards, props, card models, chapters, flags,
# placements, the story graph, batch exports and Caelum modpack builds.
EP3_ONLY_MCP_PREFIXES = ("card_", "prop_")
# Prop tools that read the Episode I&II props (props_ep12.json) too; replacing models and motions stays Episode III.
EP12_PROP_MCP = frozenset({"prop_list", "prop_export"})
EP3_ONLY_MCP = frozenset({"project_build", "quest_list_chapters", "quest_get_chapter",
                          "quest_set_chapter", "quest_new_chapter", "quest_flags", "quest_name_flag", "quest_story_graph",
                          "quest_list_download_quests", "quest_new_download_quest", "quest_edit_download_quest",
                          "quest_export_download_quest", "quest_get_download_dialogue", "quest_set_download_dialogue", "quest_get_episode_text", "quest_set_episode_text"})


# MCP tools for Episode I&II projects only.
EP12_ONLY_MCP = frozenset({"project_build_changed_files"})


def mcp_enabled(report, name):
    if name in EP12_ONLY_MCP:
        return is_ep12(report)
    if name in EP12_PROP_MCP:
        return True
    return not is_ep12(report) or not (name in EP3_ONLY_MCP or name.startswith(EP3_ONLY_MCP_PREFIXES))


def has_tables(report, feature):
    """True when the disc's build has the executable tables a feature reads (always on Episode III)."""
    if feature not in TABLE_FEATURES:
        raise ValueError("Unknown table feature: " + feature)
    if not is_ep12(report):
        return True
    row = build_for(report["identity"].get("disc_id"), report["identity"].get("revision"), report["identity"].get("dol_sha256"))
    if row:
        return feature in row.get("tables", {})
    if feature in LOCATABLE:   # a build not in game_profiles.json: its tables found in its own executable
        from . import ep12_tables
        return bool((ep12_tables.for_report(report) or {}).get(feature))
    return False


def require_ep3(report, what):
    """Refuse an Episode III-only feature on an Episode I&II disc (a readable error, never wrong data)."""
    if is_ep12(report):
        raise FormatError(f"{what} is not available for Episode I&II discs yet: it reads Episode III game tables.")


def limited_note(report):
    """One line for the window: which tabs an Episode I&II disc offers; '' on Episode III."""
    if not is_ep12(report):
        return ""
    return ("Episode I&II disc: limited mode. Scenes, Characters, NPCs, Textures, Audio and Quests are available; "
            "Episode III tabs and tools are off.")


def batch_enabled(report, label):
    """Whether a Batch Export menu entry works on this disc (Export All Textures: both games)."""
    return not is_ep12(report) or label not in EP3_ONLY_BATCH
