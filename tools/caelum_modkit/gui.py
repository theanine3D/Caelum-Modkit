"""Desktop asset browser with project-based texture and card-stat editing."""
from __future__ import annotations

from .scroll_frame import add_scrollbars
from . import console_log

import concurrent.futures
import hashlib
import json
import os
import math
import queue
import threading
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from .table_sort import SortableTreeview
from .props_tab import PropsTab
from .cards_tab import CardsTab
from .audio_tab import AudioTab, MUSIC_ACTIONS
from . import VERSION
from .catalog import CAPABILITIES, Cancelled, atomic_json, capabilities, resolve
from .index_cache import load_index
from .formats import FormatError
from .preview import mesh_preview
from .project import Project, PACK_REGIONS
from . import adx, character_assembly, character_catalog, character_gltf, character_import, model_export, musyx, dice_text, shop_text, text_archive, uistate
from . import character_parts
from .audio_player import AudioPlayer
from .viewport import OrbitView
from .ai_parameters import is_asset as is_ai_asset
from . import particle_tables
from . import game_profiles, i18n
from .battle_maps import kind as battle_kind
from .episode_text import is_episode as is_episode_script

CATEGORIES = ("Scenes", "Props", "Characters", "NPCs", "Textures", "Audio", "Quests", "Battles", "Cards", "Creatures", "Items", "Parameters", "Text", "Files", "Audit")   # Battles beside Quests (0.7.55)


def set_window_icon(root):
    """Caelum Modkit's icon (Caelum's icon in red, res/caelum_modkit.png / .ico) on the main window and, through
    iconphoto(True), on every window it opens; Windows also takes the .ico for the taskbar."""
    folder = Path(__file__).with_name("res")
    try:
        root._modkit_icon = tk.PhotoImage(file=str(folder / "caelum_modkit.png"))
        root.iconphoto(True, root._modkit_icon)
        if sys.platform == "win32":
            root.iconbitmap(default=str(folder / "caelum_modkit.ico"))
    except (tk.TclError, OSError):
        pass   # an icon is a convenience; the Modkit runs without one


class DetailsText:
    """Read access to the details shown (tests and status hooks used to read a text widget)."""
    def __init__(self, app):
        self.app = app

    def get(self, *_):
        return getattr(self.app, "details_text", "")


def character_details(r):
    """The parts list of a named appearance: where every piece comes from."""
    lines = [f"{r['name']}", f"Source: {r['table']} record {r['index']} ({r['disc']}), class {r['class_index']}",
             f"Proportions: {r['proportions'][0]:.3f}, {r['proportions'][1]:.3f}", "", "Parts (file opened by the game's loader):"]
    for role in ("body", "head", "hair", "cap"):
        part = r["parts"].get(role)
        if part:
            attach = r.get("attachments", {}).get(role)
            where = f" · attached at body node {attach['index']}" if attach and role != "body" else ""
            story = part.get("story_model")
            source = f" · {story['bml']} model {story['ordinal']}" if story else ""
            lines.append(f"  {role:5} {part['requested_name']}  (asset {part['selected_asset']}){source}{where}")
    if r.get("model_source"):
        # character_catalog.story_models: the loader's parts are loaded, then swapped for the story model's.
        loaded = ", ".join(p["requested_name"] for p in r.get("appearance_parts", {}).values())
        lines += [r["model_source"] + ".", f"The loader's own {loaded} are loaded but not drawn."]
    lines += ["", "Textures (archive #ordinal):"]
    for role, entries in r["textures"].items():
        for e in entries:
            lines.append(f"  {role:9} {e['bank']} #{e['ordinal']}  {e['requested_name']}")
    morph = r.get("morph_sources", {})
    if morph.get("selected"):
        lines += ["", f"Proportion morph: sector {morph['sector']}, shapes blended:"]
        for m in morph["selected"]:
            lines.append(f"  shape {m['shape']} weight {m['weight']:.3f}  head {morph['bank']} #{m['head']['ordinal']}, "
                         f"body #{m['body']['ordinal']}")
    return "\n".join(lines)


def field_npc_details(n):
    """Where a field NPC class's model and textures come from."""
    if n["cls"] == character_catalog.EP12_NPC_CLASS:   # an Episode I&II NPC model file (character_catalog.ep12_field_npcs)
        lines = [n["name"], "Episode I&II NPC model: the game class that loads it is not traced yet.", ""]
        if n["kind"] == "bml":
            lines.append(f"Model: {n['container']} → {n['model_name']} (model {n['model_ordinal']})")
            lines.append(f"Textures: {n['texture_name']} in the same BML, bound by position")
        else:
            lines.append(f"Model: {n['model_name']}, the first object of its root list")
            lines.append(f"Textures: {n['texture_name']}, the texture bank of the same code, bound by position")
        lines += ["", "Rest pose: no motion is applied. Copies of this file inside GSL archives are not shown here."]
        return "\n".join(lines)
    lines = [n["name"], f"Game class: {n['cls']}", ""]
    if n["kind"] == "bml":
        lines.append(f"Model: {n['container']} → {n['model_name']} (model 0, as the class constructor draws it)")
        lines.append(f"Textures: {n['texture_name']} in the same BML, bound by position")
        lines.append(f"Loader record: {n['evidence']} (PAL address)")
    else:
        lines.append(f"Model: {n['model_name']}, the first object of its root list (RelFile_ApplyRelocations)")
        lines.append(f"Textures: {n['texture_name']}, loaded with it, bound by position")
        lines.append(f"Loaded by: {n['evidence']} (PAL)")
    lines += ["", "Drawn by TObjNpcBase_Render with the chunk drawers, double-sided. Rest pose: no motion is applied."]
    return "\n".join(lines)


def last_disc_file():
    from .index_cache import default_directory
    return default_directory().parent / "last_disc.json"


def read_last_disc():
    """The disc opened last, if it is still there; None keeps the empty start."""
    try:
        path = json.loads(last_disc_file().read_text(encoding="utf-8"))["disc"]
        return path if Path(path).is_file() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_last_disc(path):
    try:
        last_disc_file().parent.mkdir(parents=True, exist_ok=True)
        atomic_json(last_disc_file(), {"disc": str(path)})
    except OSError:
        pass  # Convenience only: never let this get in the way of the opened disc.


RECENT_LIMIT = 10


def recent_projects_file():
    from .index_cache import default_directory
    return default_directory().parent / "recent_projects.json"


def read_recent_projects():
    """Project folders opened or created most recently first; folders whose project file is gone are skipped."""
    try:
        rows = json.loads(recent_projects_file().read_text(encoding="utf-8"))["projects"]
        return [str(r) for r in rows if isinstance(r, str) and (Path(r) / "project.caelum-modkit.json").is_file()][:RECENT_LIMIT]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def write_recent_projects(rows):
    try:
        recent_projects_file().parent.mkdir(parents=True, exist_ok=True)
        atomic_json(recent_projects_file(), {"projects": [str(r) for r in rows][:RECENT_LIMIT]})
    except OSError:
        pass  # Convenience only.


def remember_project(folder):
    folder = str(Path(folder).resolve())
    rows = [r for r in read_recent_projects() if os.path.normcase(r) != os.path.normcase(folder)]
    write_recent_projects([folder] + rows)


CHARACTER_ACTIONS = ("Preview Character", "Export Character glTF…", "Import Character glTF…")
CUSTOM_CREATURES_HELP = ("Custom Creatures: this project's new creature cards (New Card…). A new card draws its base card's "
                         "model until it gets one of its own: select it, Export Creature glTF…, change the model in Blender "
                         "on the same skeleton and Import Creature GLB…. The model becomes a new file in the pack, so the "
                         "base card keeps its own. Its sounds are in Audio > Custom Sounds.")
AUTO_PREVIEW_DELAY = 250   # ms after the selection settles before its 3D preview starts (scrolling stays light)
MODEL_TABS = {"Characters", "NPCs", "Scenes", "Props", "Creatures", "Items"}
PREVIEW_KINDS = ("Ninja model", "Scene collision REL", "Scene render/set REL", "Data REL (variant unresolved)", "BML archive")


class TextureView(ttk.Frame):
    """Preview of the selected texture on a checkerboard, so transparency shows."""
    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, background="#17222e", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.image = self.photo = self.note = None
        self.message = "Select an individual texture to preview it."

    def show_message(self, text):
        self.image, self.message = None, text
        self.draw()

    def show_image(self, image, edited):
        self.image = image.convert("RGBA")
        self.note = f"{image.width}×{image.height} · " + ("current project texture" if edited else "stock texture")
        if image.info.get('caelum_palette'):
            self.note = f"Palette colours: {image.info['caelum_palette']} · " + ("current project palette" if edited else "stock palette")
        self.draw()

    def draw(self):
        canvas = self.canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if self.image is None:
            canvas.create_text(width/2, height/2, text=self.message, fill="#9fb4c7", width=max(100, width-40), justify="center")
            return
        from PIL import Image, ImageTk
        scale = min((width-20)/self.image.width, (height-40)/self.image.height, 32 if self.image.info.get('caelum_palette') else 8)
        if scale <= 0:
            return
        size = (max(1, int(self.image.width*scale)), max(1, int(self.image.height*scale)))
        shown = self.image.resize(size, Image.NEAREST if scale >= 1 else Image.BILINEAR)
        board = Image.new("RGBA", size, "#8a8a8a")
        tile = max(4, min(16, min(size)//8 or 4))
        for y in range(0, size[1], tile):
            for x in range(0, size[0], tile):
                if (x//tile+y//tile) % 2:
                    board.paste("#b5b5b5", (x, y, x+tile, y+tile))
        board.alpha_composite(shown)
        self.photo = ImageTk.PhotoImage(board)
        canvas.create_image(width/2, (height-20)/2, image=self.photo)
        canvas.create_text(width/2, height-11, text=self.note, fill="#9fb4c7")



def leftover_quest_list(data):
    """Readable summary of an Episode I/II QtOff* list: its quest titles (the text before each questNN name) or
    Challenge stages."""
    import re
    strings = [m.group().decode('latin-1') for m in re.finditer(rb'[\x20-\x7e]{4,}', data)]
    stages = [s for s in strings if s.startswith('challenge_stg')]
    if stages:
        return f"{len(stages)} Challenge Mode stages: " + ", ".join(stages)
    titles, start = [], 0
    for i, s in enumerate(strings):
        if re.fullmatch(r'quest\d+', s):
            if start < i:
                titles.append(strings[start])
            start = i + 1
    if not titles:
        files = [s for s in strings if re.fullmatch(r'quest\d+', s)]
        if files:
            return f"{len(files)} Episode I/II offline quests (titles in Shift-JIS): files " + ", ".join(files[:6]) + (" …" if len(files) > 6 else "")
        return "No named entries (an empty Episode I/II list)"
    return f"{len(titles)} Episode I/II offline quests: " + ", ".join(titles[:12]) + (" …" if len(titles) > 12 else "")

class Modkit(PropsTab, CardsTab, AudioTab):
    def __init__(self, root, disc=None, report=None):
        set_window_icon(root)
        # Finalize abandoned Tk cycles on the UI thread before new preview
        # workers can trigger GC (also required by the scene previews).
        import gc
        gc.collect()
        self.root = root
        self.report = None
        self.project = None
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.scanning = False
        self.remember_disc = False
        self.quiet_scan = False
        self.generation = 0
        self.selected = None
        self.selected_npc = None
        self.characters = None          # character_catalog.build() result for the open report
        self.characters_building = None  # the report being built for
        self.card_models = None         # card_models.catalog() for the open report (Creatures / Items / Cards tabs)
        self.card_models_building = None
        self.card_models_error = None
        self.card_banks = {}            # model asset -> [texture bank asset] a card row names (item models)
        self.preview_generation = 0
        self.preview_focus = None
        self.preview_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.preview_future = None
        root.title(f"Caelum Modkit — {VERSION}")
        root.minsize(980, 650)
        uistate.center(root, 1350, 850, (980, 650))
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Treeview", rowheight=25)
        menu = tk.Menu(root)
        project_menu = tk.Menu(menu, tearoff=False)
        idle = lambda: not self.scanning
        has_project = lambda: bool(self.project) and not self.scanning
        saved_project = lambda: has_project() and not self.project.dirty
        self.project_menu = project_menu
        self.menu_rules = []
        for label, command, rule in (("New Project…", self.new_project, lambda: bool(self.report) and idle()), ("Open Project…", self.open_project, idle),
                                     ("Save Project", self.save_project, lambda: has_project() and self.project.dirty),
                                     ("Save Project As…", self.save_project_as, has_project), ("Modpack Settings…", self.pack_settings, has_project),
                                     ("Build Modpack…", self.build_project, saved_project),
                                     ("Open Project Folder", self.reveal_project_folder, lambda: bool(self.project)),
                                     ("Close Project", self.leave_project, has_project)):
            project_menu.add_command(label=label, command=command)
            # Episode I&II discs: the Caelum modpack entries stay off (game_profiles.EP3_ONLY_MENU).
            self.menu_rules.append((label, lambda r=rule, l=label: r() and game_profiles.menu_enabled(self.report, l)))
            if label == "Open Project…":
                self.recent_menu = tk.Menu(project_menu, tearoff=False, postcommand=self.fill_recent)
                project_menu.add_cascade(label="Open Recent", menu=self.recent_menu)
                self.menu_rules.append(("Open Recent", idle))
        file_menu = tk.Menu(menu, tearoff=False)
        self.file_menu = file_menu
        self.file_menu_rules = []
        for label, command, rule in (("Import from Modpack...", self.import_modpack, has_project),
                                     ("Convert Plus Mod…", self.convert_plus_mod, lambda: has_project() and idle()),
                                     ("Clear Undo History", self.clear_undo_history, lambda: has_project() and idle()),
                                     # (a loaded disc is enough: the window reads the disc's models, never a project)
                                     ("Savefile Tools…", self.savefile_tools_window, lambda: bool(self.report) and idle())):
            file_menu.add_command(label=label, command=command)
            self.file_menu_rules.append((label, lambda r=rule, l=label: r() and game_profiles.menu_enabled(self.report, l)))
        # MCP Settings…: the Modkit's MCP server for AI agents (mcp_server; started by launch() when it is turned on).
        file_menu.add_command(label="MCP Settings…", command=self.mcp_settings_window)
        self.mcp = None
        self.mcp_window = None
        # Quit: the same path as the window's close button (offers to save an unsaved project first). Ctrl+Q works
        # from any Modkit window (bind_all), Caps Lock or not.
        file_menu.add_separator()
        file_menu.add_command(label="About the Modkit…", command=self.about_window)
        file_menu.add_command(label="Console Log…", command=self.console_window)
        file_menu.add_command(label="Quit", command=lambda: self.close(), accelerator="Ctrl+Q")
        for sequence in ("<Control-q>", "<Control-Q>"):
            root.bind_all(sequence, lambda event: (self.close(), "break")[1])
        # The old Advanced menu (Open Saved File List / Save File List: the disc inventory as JSON) is gone from the
        # interface (user request 2026-11-11); open_report / save_report stay for tests and development scripts.
        # Language (right of Project): the Modkit's own interface language (i18n.py), not the disc's region.
        from . import i18n
        language_menu = tk.Menu(menu, tearoff=False)
        self.language_menu = language_menu
        self.language = tk.StringVar(value=i18n.current())
        for code in i18n.ORDER:
            language_menu.add_radiobutton(label=i18n.LANGUAGES[code], value=code, variable=self.language,
                                          command=lambda c=code: self.switch_language(c))
        menu.add_cascade(label="File", menu=file_menu)
        menu.add_cascade(label="Project", menu=project_menu)
        menu.add_cascade(label="Language", menu=language_menu)
        root.config(menu=menu)
        toolbar = ttk.Frame(root, padding=10)
        toolbar.pack(fill="x")
        ready = lambda: bool(self.report) and idle()
        # Disc Options… (left of the toolbar): one menu for the disc commands. Each entry is enabled by its own rule
        # (update_controls); the button itself always opens, so Cancel Scan stays reachable during a scan.
        self.toolbar_rules = []
        self.disc_button = ttk.Menubutton(toolbar, text="Disc Options…")
        self.disc_menu = tk.Menu(self.disc_button, tearoff=False)
        self.disc_button.configure(menu=self.disc_menu)
        self.disc_button.pack(side="left", padx=(0, 7))
        self.disc_menu_rules = []
        for label, command, rule in (("Open Disc…", self.open_disc, idle), ("Rescan Disc", self.reindex_disc, ready),
                                     # self.cancel is replaced for each scan, so look it up when pressed.
                                     ("Cancel Scan", lambda: self.cancel.set(), lambda: self.scanning and not self.cancel.is_set()),
                                     ("Rebind Disc…", self.rebind_project, has_project)):
            self.disc_menu.add_command(label=label, command=command)
            self.disc_menu_rules.append((label, rule))
        # Tab tools: buttons that belong to a tab but not to the selected asset (right side of the toolbar,
        # shown only while their tab is open).
        self.tab_tools_frame = ttk.Frame(toolbar)
        self.tab_tools_frame.pack(side="right")
        self.tab_tools = {}
        for tab, label, command, tip in (
                ("Scenes", "Stages…", lambda: self.view_stages(), "Every battle stage: its scene files, light and fog records, music, battle camera, stage props and the battles (maps) fought on it; move a map to another stage"),
                ("Scenes", "New Scene…", lambda: self.new_scene(), "Add a battle stage the original game never had: a copy of a stock stage in one of the two free stages (10 and 16), to edit like any scene, and the battles fought on it (modpack only)"),
                ("Scenes", "New City…", lambda: self.new_city(), "Add a city scene for the offline story: a copy of a stock city, to edit like any scene; a chapter then loads it in place of its own city (Chapter window, City scene; modpack only)"),
                ("Scenes", "New Lobby…", lambda: self.new_lobby(), "Add an online card lobby after the game's 20: a copy of a stock card lobby with its own teleporter name, to edit like any scene (modpack; the server lists it)"),
                ("Audio", "Edit Jukebox…", lambda: self.edit_jukebox(), "The online lobby jukebox: its price per song and the songs a modpack adds after its 52, each playing a stock track or a new one (modpack; Caelum)"),
                ("Audio", "New Music…", lambda: self.new_music(), "Add a music track the game never had, from a WAV (or an MP3 with FFmpeg), with a label; it joins the game's music list for story cities, battle stages and the jukebox (modpack; Caelum)"),
                ("Cards", "New Card…", lambda: self.new_card(), "Add a card the original game never had: a copy of a stock card with its own number, name, stats, text and picture (modpack only; Caelum shows it with the stock card's 3D model)"),
                ("Cards", "Story Character Weapons…", lambda: self.edit_sc_weapons(), "The weapon each Story Character holds from the start of a battle (Endu: Flowen's Sword): give any character the weapon of a weapon item card, or none (modpack; Caelum)"),
                ("Characters", "New Character…", lambda: self.new_character(), "Add a character file of your own: a copy of one of the game's characters under a new name, to preview, export and import like any other. A server can then show it, for example as the performer of a concert"),
                ("NPCs", "New NPC…", lambda: self.new_npc(), "Add an NPC the original game never shows: an unused NPC model, a copy of an NPC or your own model, in one of the 21 free NPC slots (modpack only)"),
                ("Battles", "Edit COM Decks…", lambda: self.edit_com_decks(), "The decks a player picks for a COM seat in Free Battle and at online battle tables: change or hide the game's 180 decks and add new ones, up to 64 per Story Character (modpack; Caelum)"),
                ("Battles", "New Free Battle Quest…", lambda: self.new_chapter("battle"), "Make a Free Battle quest for the server from a disc battle map or a server map file (.mnm): its own map number, texts, kind and stage; listed below under Download quests"),
                ("Quests", "New Quest…", lambda: self.new_chapter(), "Make a new quest from an existing one, step by step: a story chapter (its own number and files; the original stays as it is) or a Free Battle quest for the server (Download quests, .mnm)"),
                ("Quests", "Story Graph…", lambda: self.view_story_graph(), "Both campaigns as chapters, battle maps and outcomes (next chapter, ending, chains, character episodes)"),
                ("Quests", "Flags…", lambda: self.view_flags(), "Every story flag: its meaning in the game, where the chapter scripts use it, and your names for flags")):
            button = ttk.Button(self.tab_tools_frame, text=label, command=command)
            uistate.tooltip(button, tip)
            self.tab_tools.setdefault(tab, []).append(button)
        # Files tab: Batch Export, a menu of the whole-game exports (batch_export.py), each into a folder with a
        # progress window.
        self.batch_button = ttk.Menubutton(self.tab_tools_frame, text="Batch Export")
        self.batch_menu = tk.Menu(self.batch_button, tearoff=False)
        self.batch_button.configure(menu=self.batch_menu)
        self.batch_menu.add_command(label="Export All Card Artwork", command=lambda: self.batch_export("cards"))
        self.batch_menu.add_command(label="Export All Music Tracks", command=lambda: self.batch_export("music"))
        self.batch_menu.add_command(label="Export All Textures", command=lambda: self.batch_export("textures"))
        uistate.tooltip(self.batch_button, "Export every card picture (PNG, largest size, named after the card), every "
                                           "music track (WAV) or every texture of the disc (PNG with the texture-pack "
                                           "names Caelum and Dolphin use) into a folder you choose")
        self.tab_tools.setdefault("Files", []).append(self.batch_button)
        self.batch_window = None
        self.shown_tab_tools = None
        self.identity = tk.StringVar(value="Open a PSO Episode III (or Episode I&II) disc image. Source images are always read-only.")
        ttk.Label(root, textvariable=self.identity, padding=(12, 2)).pack(fill="x")
        self.project_label = tk.StringVar(value="No project open · Use Project → New Project after opening a disc or audit")
        ttk.Label(root, textvariable=self.project_label, padding=(12, 2)).pack(fill="x")
        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="x", padx=10, pady=(8, 0))
        for name in CATEGORIES:
            self.tabs.add(ttk.Frame(self.tabs, height=1), text=name)
        self.tabs.bind("<<NotebookTabChanged>>", lambda _: self.refresh())
        filters = ttk.Frame(root, padding=(10, 7))
        filters.pack(fill="x")
        ttk.Label(filters, text="Search:").pack(side="left")
        self.search = tk.StringVar()
        field = ttk.Entry(filters, textvariable=self.search, width=55)
        field.pack(side="left", padx=8)
        field.bind("<Return>", lambda _: self.refresh())
        self.filter_button = ttk.Button(filters, text="Filter", command=self.refresh)
        self.filter_button.pack(side="left")
        # Expand All / Collapse All: shown only while the list has subcategories (groups with rows inside); the + and -
        # keys do the same anywhere in the main window except while typing in a text field.
        self.expand_button = ttk.Button(filters, text="Expand All", command=lambda: self.expand_all(True))
        self.collapse_button = ttk.Button(filters, text="Collapse All", command=lambda: self.expand_all(False))
        uistate.tooltip(self.expand_button, "Open every subcategory of the list (key +)")
        uistate.tooltip(self.collapse_button, "Close every subcategory of the list (key -)")
        for sequence, state in (("<plus>", True), ("<KP_Add>", True), ("<minus>", False), ("<KP_Subtract>", False)):
            root.bind(sequence, lambda event, s=state: self.expand_key(event, s))
        self.nested = tk.BooleanVar(value=False)
        self.nested_check = ttk.Checkbutton(filters, text="Include nested assets in Files", variable=self.nested, command=self.refresh)
        self.count = tk.StringVar()
        # Help for the open tab: what can be edited there and the rules an edit must follow (help_text.py).
        self.help_button = ttk.Button(filters, text="Help", command=self.show_help)
        self.help_button.pack(side="right", padx=(8, 0))
        ttk.Label(filters, textvariable=self.count).pack(side="right")
        # The View buttons (Preview 3D, Chapter…) sit in this row, above the top-left corner of the right pane
        # (the 3D / texture view), so the space under the view goes to the details and the Related list.
        self.filters = filters
        self.view_bar = ttk.Frame(filters)
        self.view_label = ttk.Label(self.view_bar, text="View:", foreground="#444")
        self.view_bar_x = None
        panes = ttk.Panedwindow(root, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=10)
        left = ttk.Frame(panes)
        # Right side: a draggable split between the tab's view (3D / texture / audio) and the buttons and details.
        self.right_split = ttk.Panedwindow(panes, orient="vertical")
        self.view_host = ttk.Frame(self.right_split)
        self.view_host.columnconfigure(0, weight=1);self.view_host.rowconfigure(0, weight=1)
        right = ttk.Frame(self.right_split)
        self.right_split.add(self.view_host, weight=3);self.right_split.add(right, weight=1)
        self.view_shown = True;self.split_placed = False
        self.right_split.bind("<Configure>", lambda _: self.root.after_idle(self.fit_split), add="+")
        self.right_split.bind("<Configure>", lambda _: self.root.after_idle(self.place_view_bar), add="+")
        filters.bind("<Configure>", lambda _: self.root.after_idle(self.place_view_bar), add="+")
        panes.add(left, weight=3)
        panes.add(self.right_split, weight=4)
        self.tree = SortableTreeview(left, columns=("kind", "size", "status"), selectmode="browse")
        self.tree.heading("#0", text="Source / asset")
        self.tree.heading("kind", text="Type")
        self.tree.heading("size", text="Bytes")
        self.tree.heading("status", text="You can")
        self.tree.column("#0", width=260)
        self.tree.column("kind", width=150)
        self.tree.column("size", width=75, anchor="e")
        self.tree.column("status", width=130)
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        add_scrollbars(self.tree, vertical=scroll)
        self.tree.bind("<<TreeviewSelect>>", self.selection)
        self.tree.bind("<Double-Button-1>", self.tree_double_click)
        self.orbit = OrbitView(self.view_host)
        # BML preview: one model member at a time, stepped with these arrows (bml_members / bml_step)
        self.bml_bar = ttk.Frame(self.view_host, padding=(4, 2))
        self.bml_prev = ttk.Button(self.bml_bar, text="◀", width=3, command=lambda: self.bml_step(-1))
        self.bml_label = ttk.Label(self.bml_bar, text="", anchor="center")
        self.bml_next = ttk.Button(self.bml_bar, text="▶", width=3, command=lambda: self.bml_step(1))
        self.bml_prev.pack(side="left");self.bml_label.pack(side="left", padx=6);self.bml_next.pack(side="left")
        from . import uistate as _ui
        _ui.tooltip(self.bml_prev, "Previous model in this BML file");_ui.tooltip(self.bml_next, "Next model in this BML file")
        self.bml_preview = (None, 0)   # (BML asset id, model index) of the last BML preview
        # Animation picker (lower left of the 3D preview): the reference pose, then each motion that fits the shown
        # model (model_motions.motions_for), stepped with ◀ ▶; ⏸ pauses on a frame (then ◀ ▶ under it step frames),
        # the clipboard button copies the motion's name (for the pets list of the Teaserv pets package).
        self.anim_bar = ttk.Frame(self.view_host, padding=(4, 2))
        self.anim_prev = ttk.Button(self.anim_bar, text="◀", width=3, command=lambda: self.anim_step(-1))
        self.anim_label = ttk.Label(self.anim_bar, text="", anchor="w")
        self.anim_next = ttk.Button(self.anim_bar, text="▶", width=3, command=lambda: self.anim_step(1))
        self.anim_pause = ttk.Button(self.anim_bar, text="⏸", width=3, command=self.anim_toggle)
        self.anim_copy = ttk.Button(self.anim_bar, text="⧉", width=3, command=self.anim_copy_name)
        self.anim_prev.pack(side="left");self.anim_label.pack(side="left", padx=6);self.anim_next.pack(side="left")
        self.anim_pause.pack(side="left", padx=(6, 0));self.anim_copy.pack(side="left", padx=(6, 0))
        _ui.tooltip(self.anim_prev, "Previous motion (or the reference pose); while paused: previous frame")
        _ui.tooltip(self.anim_next, "Next motion; while paused: next frame")
        _ui.tooltip(self.anim_pause, "Pause or play the motion")
        _ui.tooltip(self.anim_copy, "Copy the motion's name (for example for a pet's idle or walk motion)")
        self.anim_choice = {}          # model asset id -> 0 (reference pose) or 1 + index into its motions
        self.anim_cache = {}           # (report id, model asset id) -> motions_for result
        self.anim_shown = (None, [], 0)   # (model asset id, motions, choice) of the last preview
        self.anim_text = ""
        right.columnconfigure(0, weight=1)
        right.rowconfigure(3, weight=1)
        self.right = right
        self.texture_view = TextureView(self.view_host)
        self.player = AudioPlayer(self.view_host, self.player_tracks, self.player_selected, self.player_select, self.player_load, self.player_version)
        self.player.master_name = lambda asset_id: self.report["assets"][asset_id]["name"]
        self.viewport = None
        self.action_frame = ttk.Frame(right, padding=5)
        self.action_frame.grid(row=1, column=0, sticky="ew")
        self.action_frame.columnconfigure(1, weight=1)
        self.action_frame.bind("<Configure>", lambda event: self.layout_actions())
        self.action_hint = ttk.Label(self.action_frame, text="Select an asset to see what you can do with it.", foreground="#666")
        self.build_actions()
        self.project_hint = ttk.Label(right, text="Edits are saved in a project. Pressing an edit button offers to create one (or use the Project menu).")
        self.loop_row = ttk.Frame(right, padding=(8, 2))
        ttk.Label(self.loop_row, text="Loop start (m:ss, blank = no loop):").pack(side="left")
        self.loop_text = tk.StringVar()
        self.loop_entry = ttk.Entry(self.loop_row, textvariable=self.loop_text, width=12)
        self.loop_entry.pack(side="left", padx=6)
        self.loop_entry.bind("<Return>", lambda _: self.apply_loop())
        self.loop_apply = ttk.Button(self.loop_row, text="Apply", command=self.apply_loop)
        self.loop_apply.pack(side="left")
        self.loop_info = tk.StringVar()
        ttk.Label(self.loop_row, textvariable=self.loop_info).pack(side="left", padx=8)
        # Details above, Related below, with a draggable splitter between them: dragging it up makes the Related list
        # taller (two or more times its normal height); the details then scroll in what is left.
        background = ttk.Style().lookup("TFrame", "background") or root.cget("background")
        self.detail_split = tk.PanedWindow(right, orient="vertical", sashwidth=7, sashrelief="groove", borderwidth=0,
                                           background=background, opaqueresize=True)
        self.detail_split.grid(row=3, column=0, sticky="nsew", padx=(8, 0))
        # Details: labelled fields for an asset, or plain wrapped text (NPC information, hints). No raw data dumps.
        # They scroll in a box with a small natural height, so a tab's 3D/texture view keeps most of the pane.
        self.info_box = ttk.Frame(self.detail_split)
        self.info_box.columnconfigure(0, weight=1);self.info_box.rowconfigure(0, weight=1)
        # A read-only text box: the reader can select any part of it and copy it (Ctrl+C, or the right-click menu).
        self.info = tk.Text(self.info_box, height=5, wrap="word", relief="flat", borderwidth=0, highlightthickness=0,
                            padx=8, pady=4, background=background, cursor="xterm", font="TkDefaultFont",
                            spacing1=1, spacing3=1, takefocus=True, exportselection=True,
                            inactiveselectbackground="#c8d4e6")   # the selection stays visible after focus moves
        info_scroll = ttk.Scrollbar(self.info_box, orient="vertical", command=self.info.yview)
        self.info.configure(yscrollcommand=info_scroll.set)
        self.info.grid(row=0, column=0, sticky="nsew");info_scroll.grid(row=0, column=1, sticky="ns")
        self.info.tag_configure("key", foreground="#555")
        self.info.tag_configure("warn", foreground="#a34700")
        self.info.tag_configure("field", lmargin1=0, lmargin2=120, tabs=(120,))
        self.info.bind("<Button-1>", lambda e: self.info.focus_set(), add="+")
        self.info.bind("<Control-a>", lambda e: (self.info.tag_add("sel", "1.0", "end-1c"), "break")[1])
        menu = tk.Menu(self.info, tearoff=False)
        menu.add_command(label="Copy", command=lambda: self.info.event_generate("<<Copy>>"))
        menu.add_command(label="Select all", command=lambda: self.info.tag_add("sel", "1.0", "end-1c"))
        self.info.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        self.info.configure(state="disabled")
        self.details = DetailsText(self)
        self.related_frame = ttk.LabelFrame(self.detail_split, text="Related (double-click or Go to; drag the bar above to resize)", padding=4)
        self.related_frame.columnconfigure(0, weight=1);self.related_frame.rowconfigure(0, weight=1)
        self.related_list = tk.Listbox(self.related_frame, height=3, activestyle="none", exportselection=False)
        self.related_list.grid(row=0, column=0, sticky="nsew")
        related_scroll = ttk.Scrollbar(self.related_frame, orient="vertical", command=self.related_list.yview)
        related_scroll.grid(row=0, column=1, sticky="ns");self.related_list.configure(yscrollcommand=related_scroll.set)
        add_scrollbars(self.related_list, vertical=related_scroll)
        self.related_go = ttk.Button(self.related_frame, text="Go to", command=self.follow_related)
        self.related_go.grid(row=0, column=2, sticky="n", padx=(6, 0))
        self.related_list.bind("<Double-Button-1>", lambda _: self.follow_related())
        self.related_list.bind("<Return>", lambda _: self.follow_related())
        self.related_targets = []
        # The Related box never gets smaller than its normal three-row height; the details keep at least two lines.
        self.related_frame.update_idletasks()
        self.related_min = self.related_frame.winfo_reqheight()
        self.detail_split.add(self.info_box, minsize=44, stretch="always")
        self.detail_split.add(self.related_frame, minsize=self.related_min, stretch="never", pady=2)
        self.status = tk.StringVar(value="Open a disc or audit, then create a project to edit textures, cards and supported card text.")
        ttk.Label(root, textvariable=self.status, padding=10).pack(fill="x")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.visible_actions = None
        self.update_controls()
        self.poll_after = root.after(16, self.poll)
        root.bind('<Destroy>',self.cancel_poll,add='+')
        if report:
            self.load_report(report)
        elif disc:
            self.start_scan(disc)

    def build_actions(self):
        """Every asset action: label, handler, the assets it applies to, whether it needs a project, whether Files shows it."""
        def texture(asset):   # inside a bank or an AFS, or a GVR file of its own (Project.loose_texture)
            return asset["kind"] == "GX texture/palette" and (asset["parent"] is not None or asset["name"].lower().endswith((".gvr", ".gvp")))
        def editable_texture(asset):
            if not texture(asset) or not self.project:
                return texture(asset)
            try:
                self.project.texture_target(asset["id"])
                return True
            except Exception:
                return False
        scene = lambda a: a["kind"] == "Scene render/set REL"
        from . import quest_sets
        placements = quest_sets.is_set
        from .quest_dat import is_quest_dat
        editable_placements = lambda a: quest_sets.is_set(a) or is_quest_dat(a)   # Episode I&II quest files: per section
        from .quest_script import is_script
        # (name, group, label, order, tooltip, handler, applies, needs project, shown in Files)
        # Import and Export share one order (glTF, character, collision, lighting, PNG, WAV, raw) so pairs line up.
        table = (("Preview 3D", "View", "Preview 3D", 10, "Show the model or scene in the 3D view", self.preview, lambda a: a["kind"] in PREVIEW_KINDS, False, False),
                 ("Preview Spawn Area", "View", "Preview Spawn Area", 11, "Show the scene zoomed in on the players' spawn area (TObjPlayerSet placements in the quest/lobby sets), seen from behind the players, with what lies behind the camera cut away", self.preview_spawn, self.has_spawn, False, False),
                 ("View Chapter…", "View", "Chapter…", 22, "The chapter's battle maps, allowed story characters and battle outcomes (editable with a project)", self.view_chapter, lambda a: a["kind"] == "Story chapter descriptor" and a["depth"] == 0, False, False),
                 ("Preview Character", "View", "Preview Character", 30, "Assemble and show the selected character", self.preview_character, lambda a: False, False, False),
                 ("Export glTF…", "Export", "glTF…", 10, "Export the model; for a scene, the whole scene in one GLB: geometry, textures, texture animation, sun and fog, and collision", self.export_gltf, lambda a: a["kind"] in ("Ninja model", "Scene render/set REL") and self.model_import_owner(a) != "creature", False, False),   # one export per model, paired with its import
                 ("Export Character glTF…", "Export", "Character glTF…", 20, "Export the assembled character for Blender", self.export_character, lambda a: False, False, False),
                 ("Export Creature glTF…", "Export", "Creature glTF…", 21, "Export the creature on its skeleton (with its motions) for Blender; model on that skeleton to replace it", self.export_creature, lambda a: self.model_import_owner(a) == "creature", False, False),
                 ("Export Placements GLB…", "Export", "Placements GLB…", 15, "Export the NPCs or objects of this set for Blender, as arrows or as their models, to import into the scene's Blender file", self.export_placements, editable_placements, False, False),
                 ("Export PNG…", "Export", "PNG…", 50, "Save the selected texture as a PNG", self.export_png, editable_texture, True, False),
                 ("Export Pictures…", "Export", "Pictures…", 52, "Save every picture of this 2D package (a character episode's manga panels) as <name>.png in a folder; edit them and bring them back with Import Pictures…", self.export_pictures, lambda a: a["kind"] == "PAE 2D package", False, False),
                 ("Export WAV…", "Export", "WAV…", 60, "Save the selected audio stream as a WAV file", self.export_wav, adx.is_asset, True, False),
                 ("Export Raw Asset…", "Export", "Raw File…", 90, "Save the asset's bytes exactly as stored on the disc", self.export_raw, lambda a: self.custom_row() is None, False, True),
                 ("Import glTF…", "Import", "glTF…", 10, "Bring back a character part exported with Export glTF… (positions, normals, UVs and vertex colours, same topology; the part file is rewritten), or a whole character exported from the NPCs tab", self.import_part_gltf, lambda a: character_parts.is_part(self.report, a) and self.model_import_owner(a) in ("part", None), True, False),
                 ("Scene Culling…", "Edit", "Scene Culling…", 31, "Configure 3D distance culling for this scene", self.edit_scene_culling, scene, True, False),
                 ("Import Scene GLB…", "Import", "Scene GLB…", 10, "Bring back the whole edited scene: changed, new and deleted objects, textures, vertex colours, sun, fog and collision; a sky GLB (Export glTF… of a …s.gj sky) goes into the scene's sky", self.import_scene, scene, True, False),
                 ("Import Sky GLB…", "Import", "Sky GLB…", 11, "Bring back a sky exported with Export glTF… (any scene's sky, with its animation): model, textures and motion go into this scene's sky files", self.import_scene, self.sky_model, True, False),
                 ("Import Character glTF…", "Import", "Character glTF…", 20, "Bring back an edited character from Blender", self.import_character, lambda a: False, True, False),
                 ("Import Creature GLB…", "Import", "Creature GLB…", 21, "Bring back the creature from Blender (Export Creature glTF…): a changed model skinned to its skeleton (any shape, new textures) and its edited animations. What you did not change stays as it is", self.import_creature, lambda a: self.model_import_owner(a) == "creature", True, False),
                 ("Import Item glTF…", "Import", "Item glTF…", 22, "Bring back an animated item exported with its animation: the edited motion is written into the item model", self.import_card_motions, lambda a: self.item_is_animated(a), True, False),
                 ("Import Animations glTF…", "Import", "Animations glTF…", 24, "Bring back a model exported with its animations: each edited motion is written into the file the game loads it from", self.import_model_motions, lambda a: self.model_import_owner(a) == "animations", True, False),
                 ("Replace Item Model with GLB…", "Replace", "Item Model from GLB…", 17, "Replace this item card's model with any Blender model and its textures (the item stays within the game's item model size)", self.replace_card_model, lambda a: (self.card_model_of(a, "Items") or {}).get("texture") is not None and ((self.card_model_of(a, "Items") or {}).get("format") == "gj" or not self.item_is_animated(a)), True, False),
                 ("Play Custom Sound", "View", "Play / Stop", 12, "Play what this new card plays for the sound (its WAV, the other sound id, or the base creature's sound)", self.play_custom_sound, lambda a: self.custom_row(("sound",)) is not None, False, False),
                 ("Export Custom Sound WAV…", "Export", "WAV…", 60, "Save what this new card plays for the sound as a WAV file", self.export_custom_sound, lambda a: self.custom_row(("sound",)) is not None, True, False),
                 ("Import Custom Sound WAV…", "Import", "WAV…", 60, "Give this new card a WAV of your own for the sound (PCM, mono or stereo; it goes into the modpack)", self.import_custom_sound, lambda a: self.custom_row(("sound",)) is not None, True, False),
                 ("Use Base Sound", "Edit", "Use Base Sound", 41, "Play the base creature's own sound again for this sound", self.restore_custom_sound, lambda a: self.custom_row(("sound",), changed=True) is not None, True, False),
                 ("Use Base Model", "Edit", "Use Base Model", 41, "Draw the base card's model again (this card's own model is dropped; Undo brings it back)", self.restore_custom_model, lambda a: self.custom_row(("creature",), changed=True) is not None, True, False),
                 ("Import Placements GLB…", "Import", "Placements GLB…", 15, "Bring back moved, turned, duplicated or deleted NPCs/objects from Blender", self.import_placements, editable_placements, True, False),
                 ("Import PNG…", "Import", "PNG…", 50, "Replace the selected texture with a PNG of the same size", self.import_png, editable_texture, True, False),
                 ("Import Pictures…", "Import", "Pictures…", 52, "Replace this 2D package's pictures with the <name>.png files of a folder (each the size of the picture it replaces); one Undo step", self.import_pictures, lambda a: a["kind"] == "PAE 2D package", True, False),
                 ("Edit UI Layout…", "Edit", "UI Layout…", 40, "Open this 2D package's screens (menus, results, title ...) in the UI Layout editor: play them, move elements, change their timing, keyframes and sprites; Apply stores the package in the project", self.edit_ui_layout, lambda a: a["kind"] == "PAE 2D package", True, False),
                 ("Import WAV…", "Import", "WAV…", 60, "Replace the selected audio stream with a WAV file", self.import_wav, adx.is_asset, True, False),
                 ("Import Model GLB…", "Import", "Model GLB…", 23, "Bring back this model from Blender: a changed model (any shape, new textures; on an animated model skin it to the exported skeleton to keep its parts moving) and its edited animation. What you did not change stays as it is", self.replace_prop, lambda a: self.model_import_owner(a) == "model", True, False),
                 ("Edit Card Stats…", "Edit", "Card Stats…", 10, "Edit card cost, HP, AP, TP, movement and abilities", self.edit_cards, lambda a: a["kind"] == "Card definitions", True, False),
                 ("Edit Card Text…", "Edit", "Card Text…", 20, "Edit card names and descriptions", self.edit_card_text, lambda a: a["kind"] == "Card text", True, False),
                 ("Edit This Card's Text…", "Edit", "Card Text…", 21, "Edit the selected card's name and description (English card text; other languages in the Text tab)", self.edit_card_text_here, lambda a: a["kind"] == "Card definitions" and self.card_row() is not None, True, False),
                 ("Import Card Art PNG…", "Import", "Card Art PNG…", 51, "Give the selected card new artwork from a picture; the other versions are made from it. Use the size Export Card Art PNG wrote: 512 x 400 (big art; Story Characters: 184 x 145 full art), or 2x of it (the full art also 4x) for sharper art in Caelum. A thumbnail-size PNG (58 x 43) replaces only the thumbnail", self.import_card_art, lambda a: a["kind"] == "Card definitions" and self.card_row() is not None, True, False),
                 ("Restore Card Art", "Import", "Restore Card Art", 52,"Show the selected card's original artwork again", self.restore_card_art, lambda a: a["kind"] == "Card definitions" and self.card_art_edited(), True, False),
                 ("Copy to Clipboard", "Export", "Copy to Clipboard", 53, "Copy the picture in the 2D preview to the clipboard (a card: its largest artwork, as Export Card Art PNG writes it; not the smaller versions)", self.copy_preview_image, self.has_2d_preview, False, False),
                 ("Export Card Art PNG…", "Export", "Card Art PNG…", 51, "Save the selected card's artwork as PNGs, cropped to the part the game shows: big art 512x400 (Story Characters have none), full art 184x145, thumbnail 58x43", self.export_card_art, lambda a: a["kind"] == "Card definitions" and self.card_row() is not None, False, False),
                 ("Edit UI Text…", "Edit", "UI Text…", 30, "Edit interface text", self.edit_ui_text, lambda a: bool(text_archive.kind(a)), True, False),
                 ("Edit Dice/Status Text…", "Edit", "Dice/Status Text…", 40, "Edit dice and status text", self.edit_fixed_text, lambda a: bool(dice_text.kind(a)), True, False),
                 ("Edit Shop Text…", "Edit", "Shop Text…", 50, "Edit shop text", self.edit_shop_text, lambda a: bool(shop_text.kind(a)), True, False),
                 ("Edit AI…", "Edit", "AI…", 60, "Edit CPU opponent AI parameters", self.edit_ai, is_ai_asset, True, False),
                 ("Edit Particles…", "Edit", "Particles…", 61, "Edit the particle effects of this table: emission, size, motion, lifetime, colour, texture and flags", self.edit_particles, particle_tables.is_asset, True, False),
                 # One window for reading and editing a script (it was both View Script… and Edit Dialogue…). No project
                 # needed: without one it opens read-only.
                 ("Edit Dialogue / Script…", "Edit", "Dialogue / Script…", 64, "Read this script's labels, what starts each one (NPC talk, calls) and its dialogue; with a project open, edit its dialogue and instructions (one language file)", self.view_script, is_script, False, False),
                 ("Edit Episode Text…", "Edit", "Episode Text…", 63, "Edit the speech of this character episode (the manga cutscene; one language file)", self.edit_episode_text, is_episode_script, True, False),
                 ("Edit Placements…", "Edit", "Placements…", 65, "Edit the NPCs or objects of this set in a table: class, position, facing, flags, message labels", self.edit_placements, editable_placements, True, False),
                 ("Edit Download Quest…", "Edit", "Download Quest…", 66, "Edit this download quest's names, location, description, kind and stage (every language; one Undo step)", self.edit_download_quest, lambda a: a["kind"] == "Download quest", True, False),
                 ("Export Download Quest…", "Export", "Download Quest (.mnm)…", 16, "Write this download quest's .mnm files (every language) for the server's system/ep3/maps/<category> folder, with a category.json when the folder has none", self.export_download_quest, lambda a: a["kind"] == "Download quest", True, False),
                 ("Edit Map…", "Edit", "Map…", 70, "Edit the battle map grid, rules, starts, opponents, map AI, CPU dialogue, rewards and unavailable Story Characters", self.edit_map, lambda a: bool(battle_kind(a)) or a["kind"] == "Download quest", True, False),
                 ("Edit Sound Effects…", "Edit", "Sound Effects…", 80, "Edit sound effect banks", self.edit_sounds, lambda a: bool(musyx.kind(a)), True, False),
                 ("Choose Track…", "Edit", "Choose Track…", 85, "Point this scene at another track (story city: one of the ten story names; character episodes: any stream)", self.choose_track, lambda a: False, True, False),
                 ("Restore Track Choice", "Edit", "Restore Track Choice", 86, "Let this scene play its original track again", self.restore_track_choice, lambda a: False, True, False),
                 ("Add Track…", "Import", "Add Track…", 61, "Add a new music stream to the project from a WAV (any rate, mono or stereo)", self.add_track, lambda a: False, True, False),
                 ("Fill Slot…", "Import", "Fill Slot…", 62, "Add a stream under this missing name from a WAV, so the game plays it where it asks for that name", self.fill_slot, lambda a: False, True, False))
        self.actions = []
        for name, group, label, order, tip, command, applies, project, files in table:
            button = ttk.Button(self.view_bar if group == "View" else self.action_frame, text=label,
                                command=(lambda c=command, l=name: self.with_project(l, c)) if project else command)
            uistate.tooltip(button, tip)
            self.actions.append({"name": name, "group": group, "order": order, "button": button,
                                 "applies": applies, "project": project, "files": files})
        self.rename_lobby_button = ttk.Button(self.action_frame, text="Rename Lobby…", command=self.rename_lobby)
        self.delete_card_button = ttk.Button(self.action_frame, text="Delete Card", command=self.delete_custom_card)
        self.renumber_card_button = ttk.Button(self.action_frame, text="Change Card Number…", command=self.renumber_custom_card)
        uistate.tooltip(self.renumber_card_button, "Give this new card another number (two modpacks that add a card of the same "
                                                   "number cannot both be enabled in Caelum)")
        uistate.tooltip(self.delete_card_button, "Remove this custom card and its artwork, model and sounds; its number becomes available again")
        self.history_buttons = {
            "undo": ttk.Button(self.action_frame, text="Undo", command=lambda: self.history_action("undo")),
            "redo": ttk.Button(self.action_frame, text="Redo", command=lambda: self.history_action("redo")),
            "restore": ttk.Button(self.action_frame, text="Restore Asset", command=self.restore_bank)}
        uistate.tooltip(self.history_buttons["restore"], "Put the selected asset back to its original disc version")
        self.group_labels = {g: ttk.Label(self.action_frame, text=g + ":", foreground="#444")
                             for g in ("View", "Export", "Import", "Replace", "Edit", "Project")}
        self.action_layout = None
        self.action_tabs_for = False  # no catalog scanned yet

    def action_tabs(self):
        """Tabs holding at least one asset each action applies to, from the open catalog."""
        if self.action_tabs_for is not self.report:
            self.action_tabs_for = self.report
            for action in self.actions:
                tabs = set()
                for asset in self.report["assets"] if self.report else ():
                    if asset["category"] not in tabs and action["applies"](asset):
                        tabs.add(asset["category"])
                if self.report and action["name"] == "Edit AI…":
                    tabs.add("Battles")
                tabs.discard("Files")
                if self.report and action["name"] in ("Export PNG…", "Import PNG…", "Copy to Clipboard"):
                    tabs.add("Quests")   # a character episode's pictures, listed under their .pae (list_quest_files)
                if self.report and action["name"] in ("Edit Download Quest…", "Export Download Quest…", "Edit Map…"):
                    tabs.add("Battles")   # New Free Battle Quest… adds these files after the catalog was read
                if self.report and action["name"] in ("Edit This Card's Text…", "Export Card Art PNG…", "Import Card Art PNG…", "Restore Card Art", "Copy to Clipboard"):
                    tabs.add("Cards")   # card-row actions: they apply once a card row is selected
                if action["name"] in ("Preview 3D", "Preview Spawn Area", "Export glTF…"):
                    tabs &= MODEL_TABS
                if action["name"] in ("Play Custom Sound", "Export Custom Sound WAV…", "Import Custom Sound WAV…", "Use Base Sound"):
                    tabs = {"Audio"} if self.report else set()   # Custom Sounds rows (custom_cards)
                if action["name"] == "Use Base Model":
                    tabs = {"Creatures"} if self.report else set()   # Custom Creatures rows
                if action["files"] and self.report:
                    tabs.add("Files")
                if action["name"] in CHARACTER_ACTIONS:
                    tabs = {"NPCs"} if self.report else set()
                elif action["name"] in MUSIC_ACTIONS:
                    tabs = {"Audio"} if self.report else set()
                else:
                    for tab, key in (("Creatures", "creatures"), ("Items", "items")):
                        models = {r["model"] for r in ((self.card_models or {}).get(key) or {}).values() if r.get("model") is not None}
                        if game_profiles.is_ep12(self.report) and self.card_models is None:   # Episode I&II (ep12_models)
                            self.card_model_catalog()
                            models = {r["model"] for r in ((self.card_models or {}).get(key) or {}).values() if r.get("model") is not None}
                        if any(action["applies"](self.report["assets"][m]) for m in models):
                            tabs.add(tab)
                    if any(action["applies"](self.report["assets"][m]) for m in self.prop_models()):
                        tabs.add("Props")
                if not game_profiles.action_enabled(self.report, action["name"]):
                    tabs = set()   # an Episode III-only action on an Episode I&II disc
                tabs = {t for t in tabs if game_profiles.tab_enabled(self.report, t)}
                action["tabs"] = tabs
        return self.actions

    def action(self, name):
        """The action dict with this stable name (labels are short and may repeat across groups)."""
        return next(a for a in self.actions if a["name"] == name)

    def layout_actions(self, force=False):
        """Grouped rows (View, Export, Import, Replace, Edit, Project): one group per row, its label then its buttons
        in a fixed order, wrapping to the frame width so no label is cut off."""
        groups = getattr(self, "visible_groups", None)
        if groups is None:
            groups = self.visible_groups = []
        width = self.action_frame.winfo_width()
        key = (tuple(id(a["button"]) for a in groups), width // 8)
        if key == self.action_layout and not force:
            return
        self.action_layout = key
        for child in self.action_frame.winfo_children():
            child.grid_forget()
        # View buttons: in the top row, above the right pane (place_view_bar).
        for child in self.view_bar.winfo_children():
            child.pack_forget()
        view = sorted((a for a in groups if a["group"] == "View"), key=lambda a: a["order"])
        if view:
            self.view_label.pack(side="left", padx=(0, 4))
            for action in view:
                action["button"].pack(side="left", padx=(0, 4))
        self.view_bar_x = None
        self.root.after_idle(self.place_view_bar)
        row = 0
        if not any(a["group"] != "Project" for a in groups):
            self.action_hint.grid(row=0, column=0, columnspan=2, sticky="w", padx=3, pady=4)
            row = 1
        order = ("Export", "Import", "Replace", "Edit", "Project")
        label_width = max(l.winfo_reqwidth() for l in self.group_labels.values()) + 8
        available = max(200, (width if width > 1 else 900) - label_width - 16)
        for group in order:
            members = sorted((a for a in groups if a["group"] == group), key=lambda a: a["order"])
            if not members:
                continue
            self.group_labels[group].grid(row=row, column=0, sticky="nw", padx=(3, 6), pady=3)
            used = 0
            for action in members:
                need = action["button"].winfo_reqwidth() + 6
                if used and used + need > available:
                    row += 1; used = 0
                action["button"].grid(in_=self.action_frame, row=row, column=1, sticky="w", padx=(used + 3, 0), pady=2)
                used += need
            row += 1
        self.root.after_idle(self.fit_split)

    def place_view_bar(self):
        """Put the View buttons in the top row (search, Help) above the top-left corner of the right pane; they
        move with the splitter between the list and the right pane, never over the search controls or Help."""
        try:
            shown = any(c.winfo_manager() for c in self.view_bar.winfo_children())
        except tk.TclError:
            return   # the window is closing
        if not shown:
            if self.view_bar.winfo_manager():
                self.view_bar.place_forget()
            self.view_bar_x = None
            return
        filters = self.filters
        x = self.right_split.winfo_rootx() - filters.winfo_rootx()
        left_end = right_start = None
        for widget in filters.pack_slaves():
            side = widget.pack_info().get("side")
            if side == "left":
                left_end = max(left_end or 0, widget.winfo_x() + widget.winfo_width())
            elif side == "right":
                right_start = min(right_start if right_start is not None else 10 ** 6, widget.winfo_x())
        left_end = (left_end or 0) + 12
        right_start = right_start if right_start is not None else filters.winfo_width()
        width = self.view_bar.winfo_reqwidth()
        x = max(x, left_end)
        if x + width > right_start - 8:
            x = max(left_end, right_start - 8 - width)
        if x != self.view_bar_x or not self.view_bar.winfo_manager():
            self.view_bar_x = x
            self.view_bar.place(x=x, rely=0.5, anchor="w")
            self.view_bar.lift()

    def fit_split(self):
        """Keep the buttons, related list and a few lines of details fully visible: when the lower pane is shorter
        than they need, move the splitter up (the 3D/texture view keeps at least 150 pixels)."""
        if not self.view_shown or len(self.right_split.panes()) < 2:
            return
        self.right.update_idletasks()
        total = self.right_split.winfo_height()
        need = self.action_frame.winfo_reqheight() + max(self.related_frame.winfo_reqheight(), self.related_frame.winfo_height()) + 90 + 24
        for extra in (self.project_hint, self.loop_row):
            if extra.winfo_ismapped():need += extra.winfo_reqheight()
        if total <= 1:
            return
        sash = self.right_split.sashpos(0)
        if total - sash < need:
            self.right_split.sashpos(0, max(150, total - need))

    def show_viewport(self, category):
        """3D view on model tabs, 2D view on Textures, none elsewhere so the details get the room."""
        wanted = self.orbit if category in MODEL_TABS else self.texture_view if category in ("Textures", "Cards") else self.player if category == "Audio" else None
        if category == "Quests" and self.selected is not None and self.report:   # a character episode picture
            from . import pae
            asset = self.report["assets"][self.selected]
            if asset["kind"] == "GX texture/palette" and pae.package_of(self.report, asset) is not None:
                wanted = self.texture_view
        if wanted is self.viewport:
            return
        if self.viewport is self.player:
            self.player.stop()  # Leaving the tab stops the music.
        if self.viewport is not None:
            self.viewport.grid_remove()
        self.viewport = wanted
        if wanted is not None:
            wanted.grid(row=0, column=0, sticky="nsew")
        # The view pane is shown only on tabs with a view; elsewhere the details get the whole height.
        if wanted is not None and not self.view_shown:
            self.right_split.insert(0, self.view_host, weight=3);self.view_shown = True
        elif wanted is None and self.view_shown:
            self.right_split.forget(self.view_host);self.view_shown = False
        if wanted is not None and not self.split_placed:
            self.root.after_idle(self.place_split)

    def place_split(self):
        """First time a view shows: give it about two thirds of the height (the sash stays where the user drags it)."""
        height = self.right_split.winfo_height()
        if height > 100 and self.view_shown:
            self.right_split.sashpos(0, int(height * 0.58));self.split_placed = True
            self.fit_split()

    def tab_tool(self, label):
        """A tab tool button by its text (tests)."""
        from .i18n import source
        return next(b for buttons in self.tab_tools.values() for b in buttons if source(b.cget("text")) == label)

    def update_tab_tools(self, category):
        from .i18n import source
        # Episode I&II discs show none of the Episode III tools (game_profiles.EP3_ONLY_TOOLS).
        shown = [b for b in self.tab_tools.get(category, []) if game_profiles.tool_enabled(self.report, source(b.cget("text")))]
        key = (category, tuple(shown))
        if key != self.shown_tab_tools:
            for buttons in self.tab_tools.values():
                for b in buttons:
                    b.pack_forget()
            for b in shown:
                b.pack(side="left", padx=(7, 0))
            self.shown_tab_tools = key
        for b in shown:
            uistate.set_enabled(b, bool(self.report) and not self.scanning)

    def apply_game_limits(self):
        """Tabs an Episode I&II disc does not offer are disabled (greyed); Episode III enables every tab. When the open
        tab is turned off, Scenes opens instead."""
        before = self.category()   # Tk itself moves the selection off a tab that becomes disabled
        for index, name in enumerate(CATEGORIES):
            self.tabs.tab(index, state="normal" if game_profiles.tab_enabled(self.report, name) else "disabled")
        # Batch Export: on an Episode I&II disc only Export All Textures (card art and music are Episode III tables).
        # Set here, when a disc opens - never from update_controls: it runs every 16 ms, and on Windows Tk keeps running
        # it while a menu is open (on each mouse move), so touching the open menu there made it flicker (2026-11-23).
        for label in ("Export All Card Artwork", "Export All Music Tracks", "Export All Textures"):
            self.batch_menu.entryconfigure(label, state="normal" if game_profiles.batch_enabled(self.report, label) else "disabled")
        if not game_profiles.tab_enabled(self.report, before):
            self.tabs.select(CATEGORIES.index("Scenes"))

    def update_controls(self):
        for button, rule in self.toolbar_rules:
            uistate.set_enabled(button, rule())
        self.update_tab_tools(self.category())
        # Only touch an entry whose state changed: on Windows, configuring an entry of an open menu closes and reopens
        # it, and this runs each poll, which previously made the open Project menu flicker.
        shown = getattr(self, "menu_states", {})
        self.menu_states = shown
        for key, menu, rules in (("file", self.file_menu, self.file_menu_rules), ("disc", self.disc_menu, self.disc_menu_rules)):
            for label, rule in rules:
                state = "normal" if rule() else "disabled"
                if shown.get((key, label)) != state:
                    menu.entryconfigure(label, state=state)
                    shown[(key, label)] = state
        for label, rule in self.menu_rules:
            state = "normal" if rule() else "disabled"
            if shown.get(label) != state:
                self.project_menu.entryconfigure(label, state=state)
                shown[label] = state
        category = self.category()
        self.show_viewport(category)
        if self.viewport is self.player:
            self.player.tick()
        if category == "Files":
            if not self.nested_check.winfo_ismapped():
                self.nested_check.pack(side="left", padx=12)
        elif self.nested_check.winfo_manager():
            self.nested_check.pack_forget()
        self.place_view_bar()   # cheap: re-places only when the right pane or the search controls moved
        asset = self.report["assets"][self.selected] if self.report and self.selected is not None else None
        busy = self.scanning
        visible, needs_project = [], False
        for action in self.action_tabs():
            if category not in action["tabs"]:
                continue
            needs_project = needs_project or action["project"]
            if action["name"] in CHARACTER_ACTIONS:
                relevant = self.selected_npc is not None and self.characters is not None and not (
                    self.selected_npc[0] == "nqa" and action["name"] == "Import Character glTF…")
            elif action["name"] in MUSIC_ACTIONS:
                relevant = self.music_relevant(action["name"])
            else:
                relevant = asset is not None and action["applies"](asset)
            if not relevant:
                continue
            visible.append(action)
            # Edit buttons stay usable without a project: pressing one offers to create it (with_project).
            uistate.set_enabled(action["button"], not busy)
        if self.selected_lobby() is not None:
            visible.append({"group": "Edit", "order": 0, "button": self.rename_lobby_button})
            uistate.set_enabled(self.rename_lobby_button, not busy)
            needs_project = True
        if needs_project and (self.project is not None or any(a["project"] for a in visible)):
            history = self.history_buttons
            open_project = self.project is not None and not busy
            uistate.set_enabled(history["undo"], open_project and self.project.can_undo)
            uistate.set_enabled(history["redo"], open_project and self.project.can_redo)
            uistate.set_enabled(history["restore"], open_project and self.custom_row() is None and (
                (asset is not None and self.project.asset_modified(asset["id"])) or self.story_char_custom()))
            visible += [{"group": "Project", "order": i, "button": b} for i, b in enumerate((history["undo"], history["redo"], history["restore"]))]
        if category == "Cards" and asset is not None and self.project is not None and getattr(self, "selected_new_card", False) and self.card_row() is not None:
            visible.append({"group": "Project", "order": 4, "button": self.delete_card_button})
            uistate.set_enabled(self.delete_card_button, not busy)
            if not self.selected_new_story_card():
                visible.append({"group": "Project", "order": 5, "button": self.renumber_card_button})
                uistate.set_enabled(self.renumber_card_button, not busy)
        buttons = [a["button"] for a in visible]
        if buttons != self.visible_actions:
            self.visible_actions = buttons
            self.visible_groups = visible
            self.layout_actions(force=True)
        audio = asset is not None and self.project is not None and not busy and adx.is_asset(asset)
        if audio:
            if not self.loop_row.winfo_manager():
                self.loop_row.grid(row=2, column=0, sticky="ew")
        elif self.loop_row.winfo_manager():
            self.loop_row.grid_forget()
        if needs_project and self.project is None:
            if not self.project_hint.winfo_manager():
                self.project_hint.grid(row=2, column=0, sticky="w", padx=8)
        elif self.project_hint.winfo_manager():
            self.project_hint.grid_forget()

    def can_do(self, asset):
        """The list's "You can" column: the action groups that apply to an asset (View, Export, Import, Replace,
        Edit), "Export raw only" when only the raw export does, cached per catalog and project."""
        category = getattr(self, "refresh_tab", None) or (self.category() if hasattr(self, "tabs") else None)
        key = (id(self.report), id(self.project), category, id(self.card_models))
        if getattr(self, "can_do_key", None) != key:
            self.can_do_key, self.can_do_cache = key, {}
        cached = self.can_do_cache.get(asset["id"])
        if cached is None:
            groups = []
            for action in self.action_tabs():   # only the buttons this tab shows (Preview 3D is for model tabs)
                if action["name"] in CHARACTER_ACTIONS or action["name"] in MUSIC_ACTIONS or action["name"] == "Export Raw Asset…" or action["group"] in groups:
                    continue
                if category is not None and category not in action["tabs"]:
                    continue
                try:
                    if action["applies"](asset):
                        groups.append(action["group"])
                except Exception:
                    pass
            order = ("Edit", "Replace", "Import", "Export", "View")
            groups = [g for g in order if g in groups]
            if not groups:
                from .asset_info import motion_edit
                motion = motion_edit(asset, self.report)
                if motion is not None:
                    edit = motion[3]
                    groups = (["Edit via a character's glTF"] if "Characters or NPCs" in edit else
                              ["Edit via an NPC's glTF"] if "NPCs tab" in edit else
                              ["Export via a creature's glTF"] if "Export Creature glTF" in edit else
                              ["Nothing (not loaded)"] if "no effect in game" in edit else ["Export raw only"])
            if not groups:
                from .scene_lighting import FILES as lighting_files
                if asset["name"].lower() in lighting_files or asset["kind"] == "Texture animation":
                    groups = ["Edit via its scene"]
                elif asset["kind"] in ("GVM texture bank", "BML archive", "AFS archive", "PRS wrapper", "ACX stream collection"):
                    groups = ["Edit its contents"]
            cached = self.can_do_cache[asset["id"]] = ", ".join(groups) if groups else "Export raw only"
        return cached

    def edited_roots(self):
        """Root files with a project edit (for "Modified" in the You can column)."""
        if not self.project:
            return set()
        key = (id(self.project), tuple(sorted(self.project.edits)))
        if getattr(self, "edited_roots_key", None) != key:
            self.edited_roots_key = key
            self.edited_roots_cache = {self.project.root_id(self.report["assets"][int(k)]) for k in self.project.edits}
        return self.edited_roots_cache

    def asset_modified(self, asset_id):
        asset = self.report["assets"][asset_id]
        edits = self.project.edits if self.project else {}
        return bool(self.project) and (str(asset_id) in edits or str(asset["parent"]) in edits or
                                       self.project.root_id(asset) in self.edited_roots())

    def npc_can_do(self, kind, entry):
        """You can column of a NPCs-tab row: the character actions the buttons offer for it (same rules)."""
        if self.project:
            files = ([entry.get("model_asset"), entry.get("texture_asset")] if kind == "fld" else
                     [p.get("selected_asset") for p in entry["parts"].values()])
            if any(f is not None and self.asset_modified(f) for f in files):
                return "Modified"
        groups = []
        for action in self.actions:
            if action["name"] not in CHARACTER_ACTIONS or action["group"] in groups:
                continue
            groups.append(action["group"])
        groups = [g for g in ("Edit", "Replace", "Import", "Export", "View") if g in groups]
        text = ", ".join(groups)
        return text + " (no effect in game)" if entry.get("unused") else text

    def show_related(self, asset):
        """Fill the Related list (asset_links) for the selected asset; empty for none."""
        self.related_list.delete(0, "end");self.related_targets = []
        if asset is None or not self.report:
            return
        from .asset_links import related
        try:
            links = related(self.report, asset)
        except Exception as error:
            links = [];self.related_list.insert("end", f"(related files unavailable: {error})")
        for label, target in links:
            text = target[2] + " in " + target[1] if isinstance(target, tuple) else self.report["assets"][target]["name"]
            self.related_list.insert("end", f"{label}:  {text}");self.related_targets.append(target)
        classes = sorted({r.get("class_index") for r in (self.characters or {}).get("records", [])
                          if any(p.get("selected_asset") == asset["id"] for p in r["parts"].values())} - {None})
        if classes:
            users = [(i, r) for i, r in enumerate(self.characters["records"])
                     if any(p.get("selected_asset") == asset["id"] for p in r["parts"].values())]
            for i, r in users[:40]:
                self.related_list.insert("end", f"Character:  {r['name'] or r['table'] + ' #' + str(r['index'])}");self.related_targets.append(("appearance", i))
            self.related_motions(classes)
        elif not links:
            self.related_list.insert("end", "(no related files known)")

    def follow_related(self):
        selection = self.related_list.curselection()
        if not selection or selection[0] >= len(self.related_targets):
            return
        target = self.related_targets[selection[0]]
        if target is None:
            return
        if isinstance(target, tuple) and target[0] == "motion":
            self.go_to_motion(target[1])
            return
        if isinstance(target, tuple) and target[0] == "card":
            self.go_to_card(target[1])
            return
        if isinstance(target, tuple) and target[0] == "card_model":
            self.go_to_card_model(target[1], target[2])
            return
        if isinstance(target, tuple) and target[0] in ("custom_creature", "custom_sounds"):
            self.go_to_custom_card(target[0], target[1])
            return
        if isinstance(target, tuple) and target[0] == "appearance":
            self.go_to_appearance(target[1])
            return
        if isinstance(target, tuple) and target[0] == "quest_look":
            self.go_to_appearance(target[1], "nqa")
            return
        if isinstance(target, tuple) and target[0] == "field_npc":
            self.go_to_field_npc(target[1])
            return
        if isinstance(target, tuple) and target[0] == "town":   # the town NPC motions are listed in Files
            self.tabs.select(CATEGORIES.index("Files"));self.root.update()
            if self.search.get():
                self.search.set("")
            self.refresh()
            if self.tree.exists(f"twn{target[1]}"):
                self.tree.selection_set(f"twn{target[1]}");self.tree.see(f"twn{target[1]}");self.selection()
            return
        if isinstance(target, tuple) and target[0] == "prop":
            self.go_to_prop(target[1])
            return
        if isinstance(target, tuple) and target[0] == "placement":
            self.open_placement(target[1], target[2])
            return
        if isinstance(target, tuple):
            _, tab, text = target
            self.search.set(text);self.tabs.select(CATEGORIES.index(tab));self.root.update();self.refresh()
            self.status.set(f'Showing "{text}" in {tab}')
            return
        self.go_to_asset(target)

    def go_to_asset(self, asset_id):
        """Show an asset in its own tab and select it (filtering by name when the list would hide it)."""
        asset = self.report["assets"][asset_id]
        tab = asset["category"] if asset["category"] in CATEGORIES else "Files"
        self.tabs.select(CATEGORIES.index(tab));self.root.update()   # let the tab-change refresh run first
        if self.search.get():
            self.search.set("")
        self.refresh()
        if not self.tree.exists(str(asset_id)):
            self.search.set(asset["name"]);self.refresh()
        if not self.tree.exists(str(asset_id)) and (tab != "Files" or not self.nested.get()):   # a nested asset: list nested assets
            self.tabs.select(CATEGORIES.index("Files"));self.root.update();self.nested.set(True);self.refresh()
        if self.tree.exists(str(asset_id)):
            self.tree.selection_set(str(asset_id));self.tree.see(str(asset_id));self.selection()
            self.status.set(f"Opened {asset['name']} ({tab})")

    def _set_info(self, pieces):
        """pieces: [(text, tags)] written into the read-only details box."""
        self.info.configure(state="normal")
        self.info.delete("1.0", "end")
        for text, tags in pieces:
            self.info.insert("end", text, tags)
        self.info.configure(state="disabled")
        self.info.yview_moveto(0)

    def clear_info(self):
        self._set_info([])
        self.details_text = ""

    def write_details(self, text):
        """Plain readable text in the details area (NPC information, hints, summaries); selectable and copyable."""
        from .i18n import tr_text   # the whole text, else each paragraph, else each line (texts joined at run time)
        text = tr_text(text)
        self.details_text = text
        self._set_info([(text, ())] if text else [])

    def show_fields(self, fields):
        """Labelled rows: [(field, value)], empty values skipped (field names in grey, warnings in orange)."""
        from .i18n import tr, tr_text
        lines, pieces = [], []
        for field, value in fields:
            if not value:
                continue
            warn = field == "Warnings"
            field, value = tr(field), tr_text(str(value))   # values joined from several texts: per sentence
            if pieces:
                pieces.append(("\n", ("field",)))
            pieces.append((field + ":\t", ("field", "key")))
            pieces.append((str(value), ("field", "warn") if warn else ("field",)))
            lines.append(f"{field}: {value}")
        self.details_text = "\n".join(lines)
        self._set_info(pieces)

    def asset_fields(self, asset, issues):
        """The details of one asset as labelled fields (asset_info + where it is stored + project status)."""
        from .asset_info import describe, unused_note
        d = describe(asset, self.report)
        note = unused_note(asset) if asset["category"] in ("Characters", "Textures", "Files") and not game_profiles.is_ep12(self.report) else None
        if note:                  # a never-loaded Characters-tab file (or a texture / motion inside one)
            d = dict(d, used=note[0], edit=note[1])
        chain, cur = [], asset
        while cur["parent"] is not None:
            cur = self.report["assets"][cur["parent"]];chain.append(cur["name"])
        if chain:
            stored = "Inside " + " → ".join(chain) + f" (disc file {cur['locator'][0]['path']})"
        else:
            stored = "Disc file " + asset["locator"][0]["path"]
        modified = self.project is not None and (str(asset["id"]) in self.project.edits or str(asset["parent"]) in self.project.edits)
        status = ("Changed in this project" if modified else "Original") if self.project else "Original (no project open)"
        category = self.category()
        actions = " · ".join(f'{a["group"]}: {a["button"].cget("text")}' for a in self.action_tabs()   # the buttons this tab shows
                             if a["name"] not in CHARACTER_ACTIONS and category in a["tabs"] and a["applies"](asset))
        size = f"{asset['size']:,} bytes"
        contents = self.set_contents(asset)
        return [("Name", asset["name"]), ("Type", d["type"]), ("Size", size), ("Contents", contents), ("Stored in", stored), ("Status", status),
                ("What it is", d["what"]), ("Used by", d["used"]), ("Working with it", d["edit"]),
                ("Actions", actions or "Export raw only"), ("Warnings", "\n".join(issues))]

    def set_contents(self, asset):
        """For a placement set: how many NPCs/objects of which classes (quest_sets), else empty."""
        from . import quest_sets, quest_script, chapter_descriptor
        if asset["kind"] == "Unused Episode I/II quest list":
            try:
                from .scene_import import Reader
                return leftover_quest_list(Reader(self.report, self.project).read(asset["id"]))
            except Exception as error:
                return f"(could not read: {error})"
        if chapter_descriptor.is_descriptor(asset):
            try:
                from .scene_import import Reader
                return chapter_descriptor.summary(chapter_descriptor.parse(Reader(self.report, self.project).read(asset["id"])))
            except Exception as error:
                return f"(could not read: {error})"
        if quest_script.is_script(asset):
            try:
                from .scene_import import Reader
                script = quest_script.Script(Reader(self.report, self.project).read(asset["id"]), asset["name"], game_profiles.game(self.report))
                lines = script.dialogue();talk = sum(1 for d in lines if d["op"] == "message")
                return (f"{len(script.used_labels())} labels, {len(lines):,} text strings ({talk} messages) · "
                        f"{quest_script.LANGUAGES.get(quest_script.language(asset['name']), '')} · {script.title()}")
            except Exception as error:
                return f"(could not read: {error})"
        if asset["kind"] == "Download quest" and self.project is not None:
            from . import download_quests
            try:
                lang = asset["name"][-5]
                i = download_quests.info(download_quests.current(self.project, asset["id"]), lang)
                return (f"Map {i['number']}: {i['name']} · {i['location']} · {i['kind']} · stage {i['stage']} · {i['width']}x{i['height']} · "
                        f"{i['human_slots']} player / {i['cpu_slots']} CPU slot(s) · {download_quests.LANGUAGE_NAMES[lang]}")
            except Exception as error:
                return f"(could not read: {error})"
        from . import quest_dat
        if quest_dat.is_quest_dat(asset):   # Episode I&II quest file: its sections
            try:
                from .scene_import import Reader
                return quest_dat.summary(Reader(self.report, self.project).read(asset["id"]))
            except Exception as error:
                return f"(could not read: {error})"
        if not quest_sets.is_set(asset):
            return ""
        try:
            from .scene_import import Reader
            data = Reader(self.report, self.project).read(asset["id"])
            kind, area, counts, total = quest_sets.summary(data, asset["name"], self.report)
        except Exception as error:
            return f"(could not read: {error})"
        scene = quest_sets.scene_for(self.report, asset["name"])
        what = "NPC" if kind == "npc" else "object"
        listed = ", ".join(f"{n} × {name}" for name, n in counts[:8]) + (f", … ({len(counts) - 8} more classes)" if len(counts) > 8 else "")
        return f"{total} {what}{'s' if total != 1 else ''}: {listed}" + (f"\nPlaced in {scene['name']}" if scene else "")

    def category(self):
        """The open tab's English name (CATEGORIES), whatever language its label is shown in."""
        return CATEGORIES[self.tabs.index(self.tabs.select())]

    def show_help(self):
        """A window with the open tab's editing rules; one per tab, raised again if already open."""
        from .help_text import text_for
        tab = self.category()
        windows = getattr(self, "help_windows", {})
        self.help_windows = windows
        if tab in windows and windows[tab].winfo_exists():
            windows[tab].deiconify()
            windows[tab].lift()
            return
        window = tk.Toplevel(self.root)
        window.title(f"Caelum Modkit Help: {tab}")
        window.geometry("980x680")   # room for the help tables (warp charts)
        frame = ttk.Frame(window, padding=10)
        frame.pack(fill="both", expand=True)
        text = tk.Text(frame, wrap="word", font=("TkDefaultFont", 10), relief="flat", padx=8, pady=8)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.tag_configure("heading", font=("TkDefaultFont", 11, "bold"), spacing1=8, spacing3=3)
        self.help_render(text, text_for(tab))
        ttk.Button(window, text="Close", command=window.destroy).pack(pady=(0, 10))
        window.bind("<Escape>", lambda _: window.destroy())
        windows[tab] = window

    def help_render(self, text, body, back=None):
        """Fill a Help window's Text: headings, table rows ("|a|b|" lines: tab-stop columns, the first row bold) and
        links ("[[key]]" lines: a help subpage, help_text.PAGES; clicking one shows it with a link back)."""
        from .help_text import display_lines, page_text
        import tkinter.font as tkfont
        text.configure(state="normal")
        text.delete("1.0", "end")
        for tag in text.tag_names():
            if tag.startswith(("link", "table")):
                text.tag_delete(tag)
        text.tag_configure("link", foreground="#1a5fb4", underline=True)
        text.tag_bind("link", "<Enter>", lambda _: text.configure(cursor="hand2"))
        text.tag_bind("link", "<Leave>", lambda _: text.configure(cursor=""))
        def follow(key):
            title, page = page_text(key)
            self.help_render(text, page, back=(body, back))
        if back is not None:
            from .i18n import tr
            text.insert("end", tr("◀ Back") + "\n", ("link", "linkback"))
            # Keep the earlier parent when a subpage links to another subpage.
            parent, earlier = back if isinstance(back, tuple) else (back, None)
            text.tag_bind("linkback", "<Button-1>", lambda _: self.help_render(text, parent, back=earlier))
        lines = display_lines(body)
        font = tkfont.nametofont("TkDefaultFont")
        table, n = [], 0
        def flush():
            nonlocal table, n
            if not table:
                return
            columns = max(len(r) for r in table)
            bold = tkfont.Font(family=font.actual("family"), size=10, weight="bold")   # the header row's font
            # + 2 px per non-ASCII character: CJK glyphs come from a fallback font wider than the measured one
            widths = [max((bold if i == 0 else font).measure(r[c]) + 2 * sum(ord(ch) > 127 for ch in r[c]) if c < len(r) else 0
                          for i, r in enumerate(table)) + 18
                      for c in range(columns)]
            stops, at = [], 6   # the rows start at lmargin 6
            for w in widths[:-1]:
                at += w;stops.append(at)
            tag = f"table{n}";n += 1
            text.tag_configure(tag, tabs=stops, lmargin1=6, lmargin2=6)
            text.tag_configure(tag + "h", font=("TkDefaultFont", 10, "bold"))
            for i, row in enumerate(table):
                text.insert("end", "\t".join(row) + "\n", (tag, tag + "h") if i == 0 else (tag,))
            table = []
        for kind, content in lines:
            if kind == "table":
                table.append(content);continue
            flush()
            if kind == "link":
                key, title = content
                tag = f"link_{key}"
                text.insert("end", "→ " + title + "\n", ("link", tag))
                text.tag_bind(tag, "<Button-1>", lambda _, k=key: follow(k))
            else:
                text.insert("end", content + "\n", "heading" if kind == "heading" else ())
        flush()
        text.configure(state="disabled")
        text.yview_moveto(0)

    def open_disc(self):
        name = filedialog.askopenfilename(title="Open PSO disc (Episode III or Episode I&II)", filetypes=[("GameCube images", "*.gcm *.iso *.rvz *.wia *.gcz *.ciso"), ("All files", "*.*")])
        if name:
            self.start_scan(name)

    def reindex_disc(self):
        if self.report:
            self.start_scan(self.report["source"], force=True)

    def same_source(self, path):
        """Whether a disc path is the open project's own disc (a rescan keeps the project open)."""
        if self.project is None:
            return False
        try:
            return Path(path).resolve() == Path(self.project.report["source"]).resolve()
        except (OSError, ValueError):
            return False

    def start_scan(self, path, *, force=False):
        console_log.info("Disc scan: %s%s", path, " (rescan)" if force else "")
        if not self.same_source(path) and not self.leave_project():
            return
        if self.scanning:
            messagebox.showinfo("Scan running", "Cancel the current scan and wait for it to stop before opening another disc.")
            return
        self.scanning = True
        self.cancel = threading.Event()
        self.generation += 1
        generation = self.generation
        self.status.set("Rescanning disc…" if force else "Checking saved disc index…")
        def work():
            try:
                result = load_index(path, lambda i, n, name: self.events.put(("progress", generation, (i, n, name))) if i % 25 == 0 else None, self.cancel, force=force)
                self.events.put(("scan", generation, result))
            except Exception as error:
                self.events.put(("scan_error", generation, str(error)))
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        """Handle the workers' events, every 16 ms. A failing handler is reported (console log) and the next round
        still comes: the events after it, such as a finished preview, would otherwise wait forever."""
        self.poll_after = None
        try:
            self.handle_events()
        finally:
            if self.root.winfo_exists():
                self.poll_after = self.root.after(16, self.poll)

    def handle_events(self):
        try:
            while True:
                kind, generation, value = self.events.get_nowait()
                if console_log.verbose():
                    console_log.debug("Event %s (generation %s): %s", kind, generation,
                                      console_log._short(value if not isinstance(value, dict) else sorted(value)[:12], 200))
                if kind == "status":
                    self.status.set(value)
                    continue
                if kind == "gltf":
                    path, info = value
                    missing = f" · {len(info['missing'])} texture(s) not found: {', '.join(map(str, info['missing'][:4]))}" if info["missing"] else ""
                    if info.get("empty_in_game"):
                        missing += f" · {len(info['empty_in_game'])} slot(s) have no texture in game either"
                    self.status.set(f"Exported {Path(path).name}: {info['triangles']:,} triangles, {len(info['textures_embedded'])} texture(s){missing}")
                    continue
                if kind == "character_import":
                    self.confirm_character_import(value)
                    continue
                if kind == "story_char":
                    project, report, entry, plan = value
                    if project is self.project and report is self.report:
                        self.status.set("Review the custom model");self.confirm_story_char(entry, plan)
                    continue
                if kind in ("card_replace", "card_replace_error"):
                    if kind == "card_replace_error":
                        self.status.set("Model replacement failed");messagebox.showerror("Replace Model", value)
                    elif value[0] is self.project and value[1] is self.report:
                        self.status.set("Review the model replacement");self.confirm_card_replace(value[2])
                    continue
                if kind == "npc_replace":
                    project, report, plan = value
                    if project is self.project and report is self.report:
                        self.confirm_npc_replace(plan)
                    continue
                if kind == "npc_replace_error":
                    self.status.set("NPC model replacement refused");messagebox.showerror("Import Character glTF", value)
                    continue
                if kind == "placements_export":
                    path, info = value
                    name, count, scene = Path(path).name, info['placements'], info["scene"] or "?"
                    if info.get("meshes"):
                        self.status.set(f"Exported {name}: {count} placement(s), {info['models']} drawn with their model, {info['arrows']} as arrows; import it into the Blender file of {scene}")
                    else:
                        self.status.set(f"Exported {name}: {count} placement(s) as arrows; import it into the Blender file of {scene}")
                    if info.get("model_errors"):
                        messagebox.showwarning("Export Placements GLB", "These placements keep their arrow: their model could not be exported.\n\n"
                                               + "\n".join(info["model_errors"]))
                    continue
                if kind == "placements_import":
                    project, report, asset_id, new, lines, notes = value
                    if project is self.project and report is self.report:
                        self.confirm_placements(asset_id, new, lines, notes)
                    continue
                if kind == "placements_error":
                    title, error = value
                    self.status.set(title + " failed");messagebox.showerror(title, error)
                    continue
                if kind == 'custom_model':
                    project, card, skin = value
                    if project is self.project:self.confirm_custom_model(card, skin)
                    continue
                if kind == 'scene_import':
                    project,report,plan=value
                    if project is self.project and report is self.report:self.confirm_scene_import(plan)
                    continue
                if kind == 'prop_replace':
                    project,report,plan=value
                    if project is self.project and report is self.report:self.confirm_prop_replace(plan)
                    continue
                if kind == 'prop_motions':
                    project,report,plan=value
                    if project is self.project and report is self.report:self.confirm_prop_motions(plan)
                    continue
                if kind == 'prop_motions_error':
                    project,error=value
                    if project is self.project:
                        self.status.set('Prop animation import refused')
                        messagebox.showerror('Import prop glTF',error)
                    continue
                if kind == 'prop_replace_error':
                    project,error=value
                    if project is self.project:
                        self.status.set('Prop replacement refused')
                        messagebox.showerror('Import Model GLB',error)
                    continue
                if kind == 'scene_import_error':
                    project,error=value
                    if project is self.project:
                        self.status.set('Scene import refused')
                        messagebox.showerror('Import Scene GLB',error)
                    continue
                if kind == "character_import_error":
                    self.status.set("Character import refused")
                    messagebox.showerror("Import character glTF", value)
                    continue
                if kind == "character_gltf":
                    path, info = value
                    self.status.set(f"Exported {Path(path).name}: {info['triangles']:,} triangles, {info['joints']} joints, "
                                    f"{info['textures']} texture(s), rest pose, skinned"
                                    + (f", {info['animations']} animations (Blender: Rest pose active, the others as muted NLA tracks)" if info.get("animations") else "")
                                    + (f", with the project's edits ({info['project_edits']} edited file(s))" if info.get("project_edits") else "")
                                    + (f"; the custom model {info['custom_model']} (Import glTF brings it back)" if info.get("custom_model") else ""))
                    continue
                if kind == "gltf_error":
                    self.status.set("glTF export failed")
                    messagebox.showerror("glTF export failed", value)
                    continue
                if kind == "player":
                    self.player.loaded(generation, *value)
                    continue
                if kind in ("props", "props_error"):
                    self.props_event(kind, value)
                    continue
                if kind in ("music", "music_error"):
                    self.music_event(kind, value)
                    continue
                if kind in ("card_models", "card_models_error"):
                    if value[0] is self.report:
                        self.card_models_building = None
                        if kind == "card_models":
                            self.card_models = value[1]
                            self.action_tabs_for = None   # the card-model tabs get the actions their models allow
                            self.status.set(f"{len(self.card_models['creatures'])} creature and {len(self.card_models['items'])} "
                                            "item card models ready (from the game's own tables)")
                        else:
                            self.card_models_error = value[1]
                            self.status.set("Card models unavailable: " + value[1])
                        if self.category() in ("Creatures", "Items", "Cards"):
                            chosen = self.tree.selection()   # keep the row the user picked meanwhile
                            self.refresh()
                            if chosen and self.tree.exists(chosen[0]):
                                self.tree.selection_set(chosen[0]);self.tree.see(chosen[0]);self.selection()
                    continue
                if kind == "npc_quests":
                    key, data = value
                    if key == getattr(self, "npc_quests_building", None):
                        self.npc_quests_building = None
                        self.npc_quests_key, self.npc_quests_cache = key, data
                        if self.category() == "NPCs":
                            chosen = self.tree.selection()   # keep the row the user picked meanwhile
                            self.refresh()
                            if chosen and self.tree.exists(chosen[0]):
                                self.tree.selection_set(chosen[0]);self.tree.see(chosen[0]);self.selection()
                    continue
                if kind in ("characters", "characters_error"):
                    if value[0] is self.report:
                        self.characters_building = None
                        if kind == "characters":
                            self.characters = value[1]
                            self.status.set(f"{len(self.characters['records'])} named appearances ready "
                                            "(from the game's own loader routines; cached for this disc)")
                        else:
                            self.status.set("Character recipes failed: " + value[1])
                            messagebox.showerror("Character recipes failed", value[1])
                        if self.category() == "NPCs":
                            self.refresh()
                    continue
                if kind == "player_error":
                    self.player.failed(generation, value)
                    continue
                if kind.startswith("preview"):
                    if generation != self.preview_generation:
                        continue
                    if kind == "preview_texture":
                        self.texture_view.show_image(*value)
                    elif kind == "preview_texture_error":
                        self.texture_view.show_message("No preview for this texture:\n" + value)
                    elif kind == "preview":
                        self.orbit.load(value, self.preview_focus)
                        edited = value.get("edited") if isinstance(value, dict) else None
                        self.status.set("Geometry decoded" + (f", with the project's edits ({edited} edited file(s))" if edited else "")
                                        + ". Drag to orbit; middle-drag to pan; wheel to zoom.")
                        if isinstance(value, dict) and value.get("animation_error"):
                            self.status.set("This motion cannot be shown on this model: " + value["animation_error"])
                    else:
                        self.status.set("Preview unavailable for this variant")
                        if generation == getattr(self, "auto_preview_quiet", None):
                            self.orbit.load({"placeholder": "No 3D preview for this file:\n" + str(value)})
                        else:
                            messagebox.showinfo("Preview diagnostics", value)
                elif generation == self.generation:
                    if kind == "progress":
                        i, n, name = value
                        self.status.set(f"Indexing {i:,}/{n:,}: {name}")
                    elif kind == "scan":
                        self.scanning = False
                        note = ""
                        if self.project is not None:
                            # The open project adopts the fresh scan of its disc (newer file types and descriptions);
                            # a scan of a different disc, or a different file list, leaves the project's own catalog.
                            from .formats import FormatError
                            try:
                                if self.project.refresh_catalog(value):
                                    note = " · project catalog updated to this Modkit version"
                            except FormatError as error:
                                note = f" · the open project keeps its own catalog ({error})"
                            value = self.project.report
                        self.accept_report(value)
                        if note:
                            self.status.set(self.status.get() + note)
                        self.project_changed()
                        self.quiet_scan = False
                        if self.remember_disc:
                            write_last_disc(value["source"])
                    elif kind == "scan_error":
                        self.scanning = False
                        self.status.set(value)
                        if self.quiet_scan:
                            self.status.set(f"Could not reopen the last disc: {value}")
                        elif not self.cancel.is_set():
                            messagebox.showerror("Disc scan failed", value)
                        self.quiet_scan = False
        except queue.Empty:
            pass
        self.update_controls()

    def cancel_poll(self,event=None):
        if event is not None and event.widget is not self.root:
            return
        if self.poll_after is not None:
            self.root.after_cancel(self.poll_after);self.poll_after = None

    def accept_report(self, report):
        ident = report.get("identity") or {}
        console_log.info("Disc loaded: %s · %s rev %s · %s · %s files", report.get("source"), ident.get("disc_id"),
                         ident.get("revision"), ident.get("region"), report.get("files_count"))
        if report.get("schema") != 1 or not report.get("complete") or not isinstance(report.get("assets"), list):
            raise ValueError("Unsupported or incomplete audit report")
        from .props import reclassify_player_props
        reclassify_player_props(report)
        from .quest_sets import refresh_catalog
        refresh_catalog(report)
        self.report = report
        self.selected = None
        self.selected_npc = None
        self.characters = None
        self.card_models = None;self.card_models_error = None;self.card_banks = {}
        self.props = None;self.props_error = None;self.props_building = None
        self.preview_generation += 1
        self.orbit.load({})
        ident = report["identity"]
        build = f"  |  {ident.get('build_label') or 'unknown build'}" if game_profiles.is_ep12(report) else ""
        self.identity.set(f"{ident['title']}  |  {ident['disc_id']} rev {ident['revision']}  |  {ident['region'].upper()}{build}  |  {report['files_count']:,} files / {report['assets_count']:,} assets"
                          + ("\n" + i18n.tr(game_profiles.limited_note(report)) if game_profiles.is_ep12(report) else ""))
        self.apply_game_limits()
        cache = report.get("index_cache", {})
        if cache.get("hit"):
            outcome = f"Cached index loaded in {cache['seconds']:.1f}s"
        else:
            outcome = f"Scan complete in {report['elapsed_seconds']:.1f}s"
        self.status.set(f"{outcome} · {len(report['issues']):,} visible diagnostics" +
                        (" · " + cache["warning"] if cache.get("warning") else ""))
        self.refresh()

    def tree_has_groups(self):
        """True when a row of the list holds other rows (a subcategory such as City in Props)."""
        return any(self.tree.get_children(top) for top in self.tree.get_children(""))

    def update_tree_buttons(self):
        if not hasattr(self, "expand_button"):
            return
        show = self.tree_has_groups()
        for button in (self.expand_button, self.collapse_button):
            if show and not button.winfo_manager():
                button.pack(side="left", padx=(6, 0), after=self.filter_button if button is self.expand_button else self.expand_button)
            elif not show and button.winfo_manager():
                button.pack_forget()

    def expand_all(self, opened):
        """Open (or close) every row that holds other rows, at every depth."""
        stack = list(self.tree.get_children(""))
        while stack:
            item = stack.pop()
            children = self.tree.get_children(item)
            if children:
                self.tree.item(item, open=opened)
                stack.extend(children)
        selection = self.tree.selection()
        if opened and selection and self.tree.exists(selection[0]):
            self.tree.see(selection[0])   # only when opening: see() opens the row's parents, which would undo a collapse
        elif not opened:
            self.tree.yview_moveto(0)

    def expand_key(self, event, opened):
        """+ / - in the main window; typed characters in entry fields stay text."""
        if isinstance(event.widget, (tk.Entry, tk.Text, tk.Spinbox, ttk.Entry, ttk.Combobox, ttk.Spinbox)):
            return None
        if self.tree_has_groups():
            self.expand_all(opened)
            return "break"
        return None

    def refresh(self):
        """Refill the open tab's list. The tab is read once here for can_do (a Tk round trip per row otherwise)."""
        self.refresh_tab = self.category() if hasattr(self, "tabs") else None
        try:
            return self.refresh_list()
        finally:
            self.refresh_tab = None

    def refresh_list(self):
        if not hasattr(self, "tree"):
            return
        self.imported_selection = None
        self.selected_card_row = None;self.selected_new_card = False
        self.root.after_idle(self.list_imported_files)
        self.root.after_idle(self.update_tree_buttons)   # after this refresh (or the tab's early return) fills the list
        self.selected = None
        self.selected_music = None
        self.preview_generation += 1
        if self.preview_future:
            self.preview_future.cancel()
        try:   # Scenes: the preview flies through the scene (click, WASD, mouse look); other tabs orbit a model
            self.orbit.set_fly_mode(self.category() == "Scenes")
        except (tk.TclError, IndexError):
            pass
        self.orbit.load({})
        self.hide_bml_bar()
        self.texture_view.show_message("Select an individual texture to preview it.")
        self.write_details("")
        if hasattr(self, "related_list"):
            self.show_related(None)
        self.tree.delete(*self.tree.get_children())
        if not self.report:
            return
        category, query = self.category(), self.search.get().lower()
        self.tree.set_sort_context(category)
        self.selected_npc = None
        if category == "NPCs":
            self.list_characters(query)
            return
        if category in ("Creatures", "Items"):
            self.list_card_models(category, query)
            return
        if category == "Props":
            self.list_props(query)
            return
        if category == "Audit":
            self.count.set(f"{len(self.report['issues']):,} diagnostics")
            for i, cap in enumerate(capabilities(game_profiles.game(self.report))):
                self.tree.insert("", "end", iid="cap" + str(i), text=cap["format"], values=(cap["read"], "", cap["write"]))
            identity = self.report.get("identity", {})
            self.write_details("\n".join(line for line in (
                f"Disc: {identity.get('disc_id', '?')} revision {identity.get('revision', '?')} ({identity.get('region', '?')})",
                f"Assets found: {len(self.report['assets']):,}",
                f"Files on the disc: {self.report.get('files_count', 0):,}",
                f"Diagnostics: {len(self.report['issues']):,}",
                f"Scan time: {self.report.get('elapsed_seconds', 0):.1f} s" if self.report.get('elapsed_seconds') else "",
                "", "The list shows each format the Modkit knows: how it reads it, what it can write, and what still limits editing.") if line is not None))
            return
        from .asset_info import describe
        rows = [a for a in self.report["assets"] if ((self.nested.get() or a["depth"] == 0) if category == "Files" else a["category"] == category or category == "Battles" and is_ai_asset(a))
                and a["kind"] != "Imported modpack content"
                and not (a["locator"][0].get("new") and not (self.project and str(a["id"]) in self.project.edits))   # an added file Undo removed
                and not (a.get("clone_root") is not None and not (self.project and self.project.new_file_present(a["id"])))]   # a removed custom character's members
        if getattr(self, "types_for", None) is not self.report:   # once per catalog: 43k rows take ~0.6 s
            self.types_for, self.asset_types = self.report, {}
        types = self.asset_types
        for a in rows:
            if a["id"] not in types:
                types[a["id"]] = describe(a, self.report)["type"]
        category_rows = rows
        rows = [a for a in rows if query in (a["locator"][0]["path"] + " " + a["name"] + " " + a["kind"] + " " + types[a["id"]]).lower()]
        if category == "Battles" and not game_profiles.is_ep12(self.report):
            self.list_battle_files(category_rows, rows, types, query)   # one node per map, indexes, AI, download quests
            return
        if category == "Audio":
            self.list_audio(query, rows, types)   # subcategories: Music (by scene, tracks), Free slots, Jingles, ... (audio_tab)
            return
        if category == "Parameters":
            self.list_parameters(rows, types, query)   # subcategories, Episode I/II leftovers apart
            return
        if category == "Characters":
            self.list_character_files(rows, types, query)   # subcategories, never-loaded files apart
            return
        if category == "Scenes":
            self.list_scene_files(rows, types, query)   # city / lobby (+ Custom Lobbies) / battle subcategories
            return
        if category == "Quests" and game_profiles.is_ep12(self.report):
            self.list_ep12_quest_files(rows, types, query)   # offline quests, battle / challenge, area files by area
            return
        if category == "Quests":
            self.list_quest_files(rows, types, query)   # Hunters / Arkz story by chapter, free battle, episode pictures
            self.list_custom_chapters(rows)
            return
        self.count.set(f"{len(rows):,} assets" + (" (first 10,000 shown)" if len(rows) > 10000 else ""))
        edited_roots = {self.project.root_id(self.report["assets"][int(k)]) for k in self.project.edits} if self.project else set()
        for asset in rows[:10000]:
            modified = self.project and (str(asset["id"]) in self.project.edits or str(asset["parent"]) in self.project.edits or asset["id"] in edited_roots)
            self.tree.insert("", "end", iid=str(asset["id"]), text=asset["name"], values=(types[asset["id"]], f"{asset['size']:,}", "Modified" if modified else self.can_do(asset)))
        if category == "Files" and not game_profiles.is_ep12(self.report):
            # The player and town NPC motions (Animations tab before 0.7.41): two groups at the top of Files, so the
            # Related lists of characters and NPCs can still jump to a motion.
            self.list_town_motions(query, at=0)
            self.list_motions(query, at=0)
        if category == "Cards":
            self.list_cards(query)


    QUEST_GROUPS = (
        ("hero", "Hunters story", "one folder per chapter", True,
         "The Hunters campaign, one row per chapter (Scenario/snr_hero_NN): its descriptor hero_NN.bin (battle maps, "
         "story characters, outcomes; View Chapter…), the chapter script in five languages (map_city_scenario_h_NN_e/f/g/"
         "j/s.bin; Dialogue / Script…) and its NPC (_e.dat) and object (_o.dat) sets for the city (Placements…). The row names the "
         "chapter's first battle map and where it is fought."),
        ("dark", "Arkz story", "one folder per chapter", True,
         "The Arkz campaign, one row per chapter (Scenario/snr_dark_NN), with the same files as a Hunters chapter "
         "(dark_NN.bin, map_city_scenario_d_NN_*)."),
        ("battle", "Free battle city scripts", "", False,
         "The city scripts outside the story: battle_off (the offline free-battle city) and battle_on (online), each in "
         "five languages with its NPC and object sets."),
        ("episode", "Character episode text", "one row per episode: its language files", False,
         "The manga cutscenes of the character episodes (Scenario/<character>NN_<language>.bin): one row per episode with "
         "its file in each language. Edit → Episode Text… changes the speech; the pictures are under Character episode "
         "pictures."),
        ("pae", "Character episode pictures", "", False,
         "The 2D picture packages of the character episodes (Scenario/<character>N.pae): the still images the episode "
         "scenes show."),
        ("sets", "Placement sets", "", False, "Placements… edits them in a table; Export / Import Placements GLB… moves them in Blender over the area's scene."),
        ("other", "Other quest files", "", False, "Quest files that belong to no group above."),
    )

    def quest_group(self, asset):
        """(group key, chapter number or None) of a Quests-tab file, from its path."""
        import re
        name = asset["name"].replace("\\", "/")
        m = re.match(r"Scenario/snr_(hero|dark)_(\d+)/", name, re.I)
        if m:
            return m.group(1).lower(), int(m.group(2))
        if re.match(r"Scenario/battle_(off|on)/", name, re.I):
            return "battle", None
        if name.lower().endswith(".pae"):
            return "pae", None
        m = re.fullmatch(r"Scenario/((?:kranz|silfer|inolis|lura|endu|break)\d+)_[ejfgs]\.bin", name, re.I)
        if m:
            return "episode", m.group(1).lower()
        from .quest_sets import is_set
        if is_set(asset):return "sets", None
        return "other", None

    def chapter_label(self, side, number, files):
        """"Chapter N: <first battle map's title>, <place>" from the chapter's descriptor (the project's version)."""
        from . import chapter_descriptor as cd, stages
        if getattr(self, "_quest_places", None) is None or self._quest_places[0] is not self.report:
            try:
                places = stages.map_places(self.report, self.project)
            except Exception:
                places = {}
            self._quest_places = (self.report, places)
        places = self._quest_places[1]
        label = f"Chapter {number}"
        descriptor = next((a for a in files if cd.is_descriptor(a)), None)
        if descriptor is None:
            return label
        try:
            from .scene_import import Reader
            maps = [m["map"] for m in cd.parse(Reader(self.report, self.project).read(descriptor["id"]))["maps"]]
        except Exception:
            return label
        if not maps:
            return label
        first = places.get(maps[0], f"map {maps[0]}")
        if len(maps) > 2:
            return f"Chapter {number}: {first} (+{len(maps) - 1} more maps)"
        return f"Chapter {number}: {first} (+1 more map)" if len(maps) == 2 else f"Chapter {number}: {first}"

    def list_quest_files(self, rows, types, query):
        """Quests tab: Hunters story and Arkz story with one row per chapter (its files under it), the free-battle city
        scripts, the character episode pictures and anything else; files New Chapter… added go under Custom chapters
        (list_custom_chapters). A search opens the groups it matches."""
        self.count.set(f"{len(rows):,} assets")
        self.quest_groups = {}
        def add(parent, asset):
            self.tree.insert(parent, "end", iid=str(asset["id"]), text=asset["name"],
                             values=(types[asset["id"]], f"{asset['size']:,}",
                                     "Modified" if self.project and self.asset_modified(asset["id"]) else self.can_do(asset)))
        by_group = {}
        for asset in rows:
            if self.project is not None and self.project.is_new_file(asset["id"]) and asset["name"].lower().startswith("scenario/"):
                add("", asset)   # list_custom_chapters moves it under Custom chapters
                continue
            key, number = self.quest_group(asset)
            by_group.setdefault(key, {}).setdefault(number, []).append(asset)
        for key, title, note, opened, _ in self.QUEST_GROUPS:
            members = by_group.get(key)
            if not members:
                continue
            iid = "qgr" + key
            self.quest_groups[iid] = ("group", key)
            if key == "episode":   # one row per episode, its language files under it
                self.tree.insert("", "end", iid=iid, text=f"{title} ({len(members)} episodes)", values=(note, "", ""),
                                 open=opened or bool(query))
                for stem, files in sorted(members.items()):
                    row = f"qep{stem}"
                    self.quest_groups[row] = ("group", key)
                    self.tree.insert(iid, "end", iid=row, text=self.episode_label(stem), values=(f"{len(files)} language file(s)", "", ""),
                                     open=bool(query))
                    for asset in sorted(files, key=lambda a: a["name"]):
                        add(row, asset)
                continue
            if key in ("hero", "dark"):
                self.tree.insert("", "end", iid=iid, text=f"{title} ({len(members)} chapters)", values=(note, "", ""),
                                 open=opened or bool(query))
                for number, files in sorted(members.items(), key=lambda kv: kv[0] or 0):
                    row = f"qch{key}{number}"
                    self.quest_groups[row] = ("chapter", (key, number))
                    self.tree.insert(iid, "end", iid=row, text=self.chapter_label(key, number, files),
                                     values=(f"Scenario/snr_{key}_{number:02d}", "", ""), open=bool(query))
                    for asset in files:
                        add(row, asset)
            else:
                files = [a for group in members.values() for a in group]
                self.tree.insert("", "end", iid=iid, text=f"{title} ({len(files)})", values=(note, "", ""),
                                 open=opened or bool(query))
                for asset in files:
                    add(iid, asset)
                    if key == "pae":
                        self.list_pae_pictures(asset, query)

    def episode_label(self, stem):
        """"break01: Break · <first line of its English text>"."""
        import re
        from . import episode_text
        names = {"kranz": "Kranz", "silfer": "Sil'fer", "inolis": "Ino'lis", "lura": "Lura", "endu": "Endu", "break": "Break"}
        name = re.match(r"[a-z]+", stem).group(0)
        label = f"{stem}: {names.get(name, name)}"
        asset = next((a for a in self.report["assets"] if a["depth"] == 0 and a["name"].lower() == f"scenario/{stem}_e.bin"), None)
        if asset is not None:
            try:
                texts = episode_text.texts(episode_text.current(self.report, self.project, asset["id"]), "E")
                first = next((t for t in texts[1:] if t), "")
                first = first.replace(episode_text.PAGE, "").replace(episode_text.WAIT, " ").split("\n")[0].strip()
                if first:label += f" · {first[:48]}"
            except Exception:
                pass
        return label

    EP12_QUEST_GROUPS = (
        ("quests", "Offline quests", "one row per quest: its script in each language",
         "The offline quests (Quest/questNN_<lang>.bin): one row per quest number, titled from its English script, with "
         "the script in every language and its placement file (questNN_j.dat at the disc root, for every language). "
         "Dialogue / Script… shows its labels, instructions and dialogue and, with a project open, edits them. "
         "Placements… on the .dat edits "
         "the quest's objects and enemies, one floor at a time."),
        ("battle", "Battle mode", "rules scripts per stage",
         "Battle mode stage scripts (battle_mlt_stgN_<lang>.bin) and their Japanese stage data."),
        ("challenge", "Challenge mode", "scripts per stage",
         "Challenge mode stage scripts (challenge_mlt_stgN / challenge2_mlt_stgN_<lang>.bin) and their stage data."),
        ("scripts", "Area scripts", "one folder per area",
         "The scripts each area runs (map_<area>_<lang>.bin; _u for Ultimate), inside the area's GSL archive or on the "
         "disc. An archive's copy is the one the game reads while that area is loaded."),
        ("sets", "Placement sets", "one folder per area",
         "Enemy (e.dat) and object (o.dat) sets of every area, mostly inside gsl_set_enemy.gsl / gsl_set_object.gsl. "
         "Placements… edits them in a table; Export / Import Placements GLB… moves them in Blender over the area's "
         "scene. Object types come from the game's own per-area tables; enemy and NPC names come from newserv."),
        ("events", "Event lists", "one folder per area", "Area event lists (.evt), read-only for now."),
        ("lists", "Quest lists", "", "The offline quest and challenge lists (QtOffTitleList_<lang>.rel, QtOffChallenge*.rel), read-only for now."),
        ("other", "Other quest files", "", "Quest files that belong to no group above."),
    )

    def ep12_quest_group(self, asset):
        """(group key, subgroup) of a Quests-tab file on an Episode I&II disc."""
        import re
        from . import quest_sets
        name = asset["name"].replace("\\", "/").lower().rsplit("/", 1)[-1]
        m = re.fullmatch(r"quest(\d+)_[efgjs]\.(bin|dat)", name)
        if m:
            return "quests", int(m.group(1))
        if name.startswith("battle_mlt"):
            return "battle", None
        if name.startswith(("challenge_mlt", "challenge2_mlt")):
            return "challenge", None
        if name.startswith("qtoff"):
            return "lists", None
        m = re.match(r"(map_[a-z]+\d*)", name)
        area_of = quest_sets.types_ep12()["files"]
        areas = quest_sets.types_ep12()["areas"]
        if name.endswith(".evt") and m:
            base = re.sub(r"\d+$", "", m.group(1))
            return "events", next((areas[a] for f, a in area_of.items() if f == m.group(1)), base)
        if asset["kind"] in ("NPC placement set", "Object placement set") and m:
            area = area_of.get(m.group(1))
            return "sets", areas[area] if area is not None else m.group(1)
        if asset["kind"] == "Quest bytecode" and m:
            return "scripts", m.group(1).replace("map_", "")
        return "other", None

    def list_ep12_quest_files(self, rows, types, query):
        """Quests tab on an Episode I&II disc: groups and subgroups by what the files are (EP12_QUEST_GROUPS)."""
        from .catalog import resolve
        self.count.set(f"{len(rows):,} assets")
        self.quest_groups = {}
        def add(parent, asset):
            self.tree.insert(parent, "end", iid=str(asset["id"]), text=asset["name"].rsplit("/", 1)[-1],
                             values=(types[asset["id"]], f"{asset['size']:,}",
                                     "Modified" if self.project and self.asset_modified(asset["id"]) else self.can_do(asset)))
        by_group = {}
        for asset in rows:
            key, sub = self.ep12_quest_group(asset)
            by_group.setdefault(key, {}).setdefault(sub, []).append(asset)
        for key, title, note, about in self.EP12_QUEST_GROUPS:
            members = by_group.get(key)
            if not members:
                continue
            iid = "qgr" + key
            self.quest_groups[iid] = ("ep12", about)
            total = sum(len(v) for v in members.values())
            subs = [k for k in members if k is not None]
            self.tree.insert("", "end", iid=iid, text=f"{title} ({len(subs) if key == 'quests' else total})",
                             values=(note, "", ""), open=bool(query))
            for sub in sorted(members, key=lambda k: (k is None, str(k).zfill(4) if isinstance(k, int) else str(k))):
                files = sorted(members[sub], key=lambda a: a["name"].lower())
                if sub is None:
                    for asset in files:
                        add(iid, asset)
                    continue
                row = f"qch{key}{sub}"
                label = f"{sub}"
                if key == "quests":
                    english = next((a for a in files if a["name"].lower().endswith("_e.bin")), None)
                    label = f"Quest {sub}"
                    if english is not None:
                        try:
                            label += ": " + resolve(self.report, english["id"])[0x14:0x34].split(b"\0")[0].decode("latin-1")
                        except Exception:
                            pass
                self.quest_groups[row] = ("ep12", about)
                self.tree.insert(iid, "end", iid=row, text=f"{label} ({len(files)})", values=("", "", ""), open=bool(query))
                for asset in files:
                    add(row, asset)

    def list_pae_pictures(self, package, query):
        """A character episode package's pictures (pae.py: its GVM textures, named from its texture table) under its
        row; select one for the 2D view, Export PNG… / Import PNG…."""
        from . import pae
        pictures = pae.picture_assets(self.report, package["id"])
        names = pae.names_of(self.report, self.project, package["id"])
        for name, asset in zip(names, pictures):
            if self.tree.exists(str(asset["id"])):
                continue
            modified = self.project and self.asset_modified(asset["id"])
            self.tree.insert(str(package["id"]), "end", iid=str(asset["id"]), text=name,
                             values=("Manga picture (texture)", f"{asset['size']:,}", "Modified" if modified else self.can_do(asset)))
        if query:
            self.tree.item(str(package["id"]), open=True)

    def edit_ui_layout(self):
        """Edit -> UI Layout…: the package's animation layer (pae_editor). Apply stores the whole .pae as one Undo step
        (pae_anim.apply); texture edits of the same package build into it."""
        if self.selected is None or not self.project:
            return
        asset = self.report["assets"][self.selected]
        if asset["kind"] != "PAE 2D package":
            return
        from . import pae_anim
        from .pae_editor import PaeEditor
        def on_apply(anim):
            done = []
            self.project_action(lambda: done.append(pae_anim.apply(self.project, asset["id"], anim)))
            if not done:
                return False
            self.status.set(f"{asset['name']}: UI layout stored in the project. Save the project and build the modpack; "
                            "Undo reverts it." if done[0] else f"{asset['name']}: no change from the project's version.")
            return True
        try:
            return PaeEditor(self.root, self.report, self.project, asset["id"], on_apply)
        except Exception as error:
            messagebox.showerror("UI Layout", str(error))

    def export_pictures(self):
        from . import pae
        if self.selected is None:
            return
        folder = filedialog.askdirectory(title="Export the pictures into this folder")
        if not folder:
            return
        try:
            paths = pae.export_pictures(self.report, self.project, self.selected, folder)
        except Exception as error:
            messagebox.showerror("Export Pictures", str(error));return
        self.status.set(f"{len(paths)} pictures exported to {folder} (<name>.png). Edit them at the same size and use "
                        "Import Pictures… to bring them back.")

    def import_pictures(self):
        from . import pae
        if self.selected is None or not self.project:
            return
        folder = filedialog.askdirectory(title="Import the <name>.png pictures of this folder")
        if not folder:
            return
        def action():
            done = pae.import_pictures(self.project, self.selected, folder)
            if done:
                self.status.set(f"{len(done)} pictures replaced: {', '.join(done[:8])}. Save the project before building; Undo reverts them.")
            else:
                self.status.set("No picture changed: that folder has no <name>.png that differs from the current pictures.")
        self.project_action(action)

    def show_quest_group(self, iid):
        what, key = self.quest_groups.get(iid, (None, None))
        self.selected = None;self.selected_npc = None
        self.orbit.load({})
        if what == "ep12":   # an Episode I&II Quests-tab group (EP12_QUEST_GROUPS)
            self.write_details(key)
        elif what == "group":
            about = next((g for g in self.QUEST_GROUPS if g[0] == key), None)
            self.write_details(about[4] if about else "")
        elif what == "chapter":
            side, number = key
            self.write_details(f"{'Hunters' if side == 'hero' else 'Arkz'} chapter {number}: "
                               f"{self.tree.item(iid)['text'].split(': ', 1)[-1]}\n\n"
                               "Select its descriptor (hero_NN.bin / dark_NN.bin) and press View Chapter… for its battle maps, "
                               "story characters, outcomes and city scene; Dialogue / Script… opens a chapter script, Placements… an "
                               "NPC or object set.")
        self.show_related(None)
        self.update_controls()

    def list_custom_chapters(self, rows):
        """Quests tab: the files New Chapter… added, under "Custom chapters", one node per chapter folder."""
        if self.project is None:
            return
        from . import chapter_creator
        added = [a for a in rows if self.project.is_new_file(a["id"]) and self.tree.exists(str(a["id"]))
                 and a["name"].lower().startswith("scenario/snr_")]
        if not added:
            return
        self.insert_custom_chapters(added)

    def list_download_quests(self, rows):
        """Battles tab: the download quests this project adds (New Quest… / New Free Battle Quest…), one node per map
        number, at the top beside the disc's battle maps."""
        if self.project is None:
            return
        quests = [a for a in rows if self.project.is_new_file(a["id"]) and self.tree.exists(str(a["id"])) and a["kind"] == "Download quest"]
        if quests:   # one node per map number
            from . import download_quests
            self.tree.insert("", 0, iid="grpqdq", text=f"Download quests for the server ({len({a['name'][16:22] for a in quests})})",
                             open=True, values=("added by this project (New Free Battle Quest…)", "", ""))
            for number in sorted({a["name"][16:22] for a in quests}):
                files = [a for a in quests if a["name"][16:22] == number]
                try:
                    title = download_quests.info(download_quests.current(self.project, files[0]["id"]))["name"]
                except Exception:
                    title = ""
                iid = f"grpqdq{number}"
                self.tree.insert("grpqdq", "end", iid=iid, text=f"Map {int(number)}" + (f": {title}" if title else "") + f" ({len(files)} languages)",
                                 open=True, values=("download quest", "", ""))
                for a in files:
                    self.tree.move(str(a["id"]), iid, "end")

    BATTLE_GROUPS = (("bgrmap", "Battle maps", "one node per map: its language files"),
                     ("bgridx", "Map lists (selection indexes)", "the maps the game offers, per language"),
                     ("bgrai", "AI personalities", "CPU opponent AI tables"),
                     ("bgroth", "Other battle files", ""))

    def battle_titles(self):
        """{map number: title} from the English selection index as the project has it (stages.map_rows); cached per catalog."""
        cache = getattr(self, "_battle_titles", None)
        if cache is None or cache[0] is not self.report or cache[1] != (self.project.state.get('cursor') if self.project else None):
            from . import stages
            try:
                titles = {number: title for number, title, *_ in stages.map_rows(self.report, self.project)}
            except Exception:
                titles = {}
            cache = self._battle_titles = (self.report, self.project.state.get('cursor') if self.project else None, titles)
        return cache[2]

    def list_battle_files(self, category_rows, rows, types, query):
        """Battles tab: Download quests for the server (list_download_quests), Battle maps (one node per map number,
        "11: Fossil Find 1", with its language files), Map lists (selection indexes), AI personalities and the rest. A
        search matches a map's title as well (all its files are then listed)."""
        from .battle_maps import kind as battle_kind
        titles = self.battle_titles()
        matched = {a["id"] for a in rows}
        if query:   # a map whose title matches brings all its files
            for a in category_rows:
                spec = battle_kind(a)
                if spec and spec[0] == "map" and query in f"{spec[2]} {titles.get(spec[2], '')}".lower():
                    matched.add(a["id"])
        shown = [a for a in category_rows if a["id"] in matched]
        self.count.set(f"{len(shown):,} assets")
        def insert(parent, asset):
            modified = self.project and self.asset_modified(asset["id"])
            self.tree.insert(parent, "end", iid=str(asset["id"]), text=asset["name"],
                             values=(types[asset["id"]], f"{asset['size']:,}", "Modified" if modified else self.can_do(asset)))
        groups, maps_by_number = {key: [] for key, _, _ in self.BATTLE_GROUPS}, {}
        for a in shown:
            spec = battle_kind(a)
            if a["kind"] == "Download quest":
                insert("", a)   # list_download_quests moves it under its group
            elif spec and spec[0] == "map":
                maps_by_number.setdefault(spec[2], []).append(a)
            elif spec and spec[0] == "index":
                groups["bgridx"].append(a)
            elif is_ai_asset(a):
                groups["bgrai"].append(a)
            else:
                groups["bgroth"].append(a)
        for key, title, note in self.BATTLE_GROUPS:
            count = len(maps_by_number) if key == "bgrmap" else len(groups[key])
            if not count:
                continue
            self.tree.insert("", "end", iid=key, text=f"{title} ({count})", open=bool(query) or key != "bgrmap" and count < 12,
                             values=(note, "", ""))
            if key == "bgrmap":
                for number in sorted(maps_by_number):
                    files = sorted(maps_by_number[number], key=lambda a: a["name"])
                    label = f"{number}: {titles[number]}" if titles.get(number) else f"Map {number}"
                    edited = any(self.project and self.asset_modified(a["id"]) for a in files)
                    self.tree.insert(key, "end", iid=f"bmp{number}", text=label + (" *" if edited else ""), open=bool(query),
                                     values=(f"{len(files)} language file(s)", "", "Modified" if edited else ""))
                    for a in files:
                        insert(f"bmp{number}", a)
            else:
                for a in groups[key]:
                    insert(key, a)
        self.list_download_quests(shown)

    def battle_group_text(self, iid):
        if iid.startswith("bmp"):
            number = int(iid[3:]);title = self.battle_titles().get(number, "")
            return (f"Battle map {number}" + (f": {title}" if title else "") + ". Its files are the same map in each language "
                    "(CardBattleMap/m<number>p_<language>.bin; the game reads the one of its language). Select one and press "
                    "Edit → Map… for its grid, starts, rules, opponents, map AI, dialogue, rewards and unavailable Story "
                    "Characters.")
        return {"bgrmap": "Battle maps: one node per map number with its language files, titled from the English map list.",
                "bgridx": "Map lists: the selection index of each language (mapinf_<language>.bin), which lists the maps the "
                          "game offers with their names and grids. Edit Map… on one opens every map of that language.",
                "bgrai": "AI personalities: the CPU opponent AI tables (select aiprm.dat, then Edit AI…).",
                "bgroth": "Other battle files."}.get(iid, "")

    def insert_custom_chapters(self, added):
        from . import chapter_creator
        self.tree.insert("", 0, iid="grpqnew", text=f"Custom chapters ({len({a['name'].rsplit('/', 1)[0] for a in added})})",
                         open=True, values=("added by this project (New Chapter…)", "", ""))
        for folder in sorted({a["name"].rsplit("/", 1)[0] for a in added}):
            side, number = folder.rsplit("_", 2)[-2], folder.rsplit("_", 1)[-1]
            iid = f"grpqch{side}{number}"
            files = [a for a in added if a["name"].rsplit("/", 1)[0] == folder]
            title = next((chapter_creator.title_of(self.project, a) for a in files if chapter_creator.title_of(self.project, a)), "")
            label = f"{chapter_creator.SIDES.get(side, side)} chapter {int(number)}" + (f": {title}" if title else "")
            self.tree.insert("grpqnew", "end", iid=iid, text=f"{label} ({len(files)} files)", open=False,
                             values=(folder, "", ""))
            for a in files:
                self.tree.move(str(a["id"]), iid, "end")

    def custom_group_text(self, iid):
        if iid == "grpcustom":
            return ("Custom cards: the cards this project adds (New Card…). Select one for its stats, text, model and "
                    "picture. caelum_new_cards.json is the project's list of them; the build turns it into the grown card "
                    "table, the TextCard files and caelum_card_alias.txt (Caelum shows new cards in the deck editor).")
        if iid.startswith("grpqdq"):
            return ("Download quests for the server: the battle maps this project adds (New Free Battle Quest…, or New Quest… in Quests), "
                    "one file per language. Edit → Download Quest… changes their texts, kind and stage, Edit → Map… their grid, starts, rules, CPU decks, map AI and dialogue; Export → Download Quest "
                    "(.mnm)… writes them for Teaserv / newserv (system/ep3/maps/<category>/), which offers them under Download "
                    "quests without a client modpack. Build Modpack leaves them out.")
        if iid == "grpqnew":
            return ("Custom chapters: the story chapters this project adds (New Chapter…), one folder each with its "
                    "descriptor, scripts and NPC / object sets. Story Graph… shows how they connect.")
        return ("A chapter this project adds (New Chapter…): its files. Select one to edit it like the stock chapter "
                "files; Story Graph… shows where the chapter is reached from.")

    def list_parameters(self, rows, types, query):
        """Parameters tab: one subcategory per kind of table (asset_info.PARAMETER_GROUPS); Episode I/II leftovers sit
        in their own, closed, group at the end so they are easy to skip. A search opens the groups it matches."""
        from .asset_info import PARAMETER_GROUPS, EP12_PARAMETER_GROUPS, EP12_SCENE_GROUPS, parameter_group
        from .asset_info import ep12_parameter_group, ep12_scene_floor
        self.count.set(f"{len(rows):,} assets")
        ep12 = game_profiles.is_ep12(self.report)
        groups = EP12_PARAMETER_GROUPS if ep12 else PARAMETER_GROUPS
        by_group = {}
        for asset in rows:
            key = ep12_parameter_group(asset) if ep12 else parameter_group(asset, types[asset["id"]])
            by_group.setdefault(key, []).append(asset)
        self.parameter_groups = {}
        def add(parent, asset):
            kind = types[asset["id"]].replace(" (Episode I/II)", "") if ep12 else types[asset["id"]]
            self.tree.insert(parent, "end", iid=str(asset["id"]), text=asset["name"],
                             values=(kind, f"{asset['size']:,}",
                                     "Modified" if self.project and self.asset_modified(asset["id"]) else self.can_do(asset)))
        for n, (key, title, note, opened, _) in enumerate(groups):
            members = by_group.get(key, [])
            if not members:
                continue
            iid = f"pgr{n}"
            self.parameter_groups[iid] = key
            self.tree.insert("", "end", iid=iid, text=f"{title} ({len(members)})", values=(note, "", ""),
                             open=opened or bool(query))
            if key != "maps":
                for asset in members:
                    add(iid, asset)
                continue
            # Episode I&II map files: a node per area of the Scenes tab (EP12_SCENE_GROUPS), the name tables last
            by_area = {}
            for asset in members:
                floor = ep12_scene_floor(asset)
                by_area.setdefault(floor[0] if floor else None, []).append(asset)
            for area, area_title, _, _, _ in EP12_SCENE_GROUPS:
                if by_area.get(area):
                    sub = f"pga{area}"
                    self.parameter_groups[sub] = key
                    self.tree.insert(iid, "end", iid=sub, text=f"{area_title} ({len(by_area[area])})", values=("", "", ""),
                                     open=bool(query))
                    for asset in by_area[area]:
                        add(sub, asset)
            for asset in by_area.get(None, []):
                add(iid, asset)

    def list_character_files(self, rows, types, query):
        """Characters tab: subcategories by what a file holds (asset_info.CHARACTER_GROUPS); the files no code or data
        names sit in a closed "Unused" group, split by what they were in Episode I/II. Members follow their file; a
        search opens the groups it matches."""
        from .asset_info import CHARACTER_GROUPS, UNUSED_CHARACTER_GROUPS, character_group
        self.count.set(f"{len(rows):,} assets")
        by_group = {}
        for asset in rows:
            by_group.setdefault(character_group(asset, game_profiles.game(self.report)), []).append(asset)
        self.character_groups = {}
        def add(parent, asset):
            self.tree.insert(parent, "end", iid=str(asset["id"]), text=asset["name"],
                             values=(types[asset["id"]], f"{asset['size']:,}",
                                     "Modified" if self.project and self.asset_modified(asset["id"]) else self.can_do(asset)))
        for key, title, note, opened, _ in CHARACTER_GROUPS:
            if key == "unused":
                members = {family: by_group.get(("unused", family), []) for family, _ in UNUSED_CHARACTER_GROUPS}
                total = sum(len(m) for m in members.values())
            else:
                members, total = by_group.get((key, None), []), len(by_group.get((key, None), []))
            if not total:
                continue
            iid = "cgr" + key
            self.character_groups[iid] = (key, None)
            self.tree.insert("", "end", iid=iid, text=f"{title} ({total})", values=(note, "", ""), open=opened or bool(query))
            if key != "unused":
                for asset in members:
                    add(iid, asset)
                continue
            for family, label in UNUSED_CHARACTER_GROUPS:
                if not members[family]:
                    continue
                sub = "cgu" + family
                self.character_groups[sub] = (key, family)
                files = len({a["locator"][0]["path"] for a in members[family]})
                self.tree.insert(iid, "end", iid=sub, text=f"{label} ({files} file{'s' if files != 1 else ''})",
                                 values=(note, "", ""), open=bool(query))
                for asset in members[family]:
                    add(sub, asset)

    def list_scene_files(self, rows, types, query):
        """Scenes tab: city, lobby and battle subcategories (asset_info.SCENE_GROUPS). The lobby group starts with
        Custom Lobbies: one row per lobby this project adds (new_lobbies), its files under it."""
        from .asset_info import SCENE_GROUPS, scene_group
        from . import new_lobbies
        self.count.set(f"{len(rows):,} assets")
        if game_profiles.is_ep12(self.report):
            return self.list_ep12_scene_files(rows, types, query)
        by_group = {}
        for asset in rows:
            by_group.setdefault(scene_group(asset), []).append(asset)
        try:
            lobbies = new_lobbies.load(self.project) if self.project else {}
        except FormatError:
            lobbies = {}
        self.scene_groups = {}
        def add(parent, asset):
            self.tree.insert(parent, "end", iid=str(asset["id"]), text=asset["name"],
                             values=(types[asset["id"]], f"{asset['size']:,}",
                                     "Modified" if self.project and self.asset_modified(asset["id"]) else self.can_do(asset)))
        for key, title, note, opened, _ in SCENE_GROUPS:
            members = by_group.get(key, [])
            custom = by_group.get("custom", []) if key == "lobby" else []
            show_custom = key == "lobby" and self.project is not None
            total = len(members) + len(custom) + (len(by_group.get("citycustom", [])) if key == "city" else 0)
            if not total and not show_custom:
                continue
            iid = "sgr" + key
            self.scene_groups[iid] = ("group", key)
            self.tree.insert("", "end", iid=iid, text=f"{title} ({total})", values=(note, "", ""), open=opened or bool(query))
            if show_custom:
                sub = "sgrcustom"
                self.scene_groups[sub] = ("custom", None)
                self.tree.insert(iid, "end", iid=sub, text=f"Custom Lobbies ({len(lobbies)})",
                                 values=("Added by this project (New Lobby…)", "", ""), open=True)
                by_number = {}
                for asset in custom:
                    found = new_lobbies.lobby_of(asset["name"])
                    by_number.setdefault(found[0] if found else None, []).append(asset)
                for number, (stem, base, name) in sorted(lobbies.items()):
                    row = f"sgl{number}"
                    self.scene_groups[row] = ("lobby", number)
                    self.tree.insert(sub, "end", iid=row, text=f"Lobby {number}: {name}",
                                     values=(f"{stem}, copy of card lobby {base - 14:02d}", "", ""), open=bool(query))
                    for asset in by_number.get(number, []):
                        add(row, asset)
                for asset in by_number.get(None, []):   # caelum_lobbies.txt
                    add(sub, asset)
            if key == "battle" and self.project is not None:
                self.list_custom_stages(iid, add)
            if key == "city" and self.project is not None:
                self.list_custom_cities(iid, add, by_group.get("citycustom", []), query)
            for asset in members:
                if self.tree.exists(str(asset["id"])):
                    continue   # already under Custom stages
                add(iid, asset)

    def list_ep12_scene_files(self, rows, types, query):
        """Scenes tab on an Episode I&II disc: one subcategory per area (asset_info.EP12_SCENE_GROUPS), a node per floor
        (EP12_SCENE_FLOORS: a row of the game's scene tables) where an area has several, its files (normal and
        Ultimate maps) under it."""
        from .asset_info import EP12_SCENE_GROUPS, EP12_SCENE_FLOORS, ep12_scene_floor, scene_group
        by_group, by_floor = {}, {}
        for asset in rows:
            by_group.setdefault(scene_group(asset, "ep12"), []).append(asset)
            floor = ep12_scene_floor(asset)
            if floor:
                by_floor.setdefault(floor[1], []).append(asset)
        self.scene_groups = {}
        def add(parent, asset):
            self.tree.insert(parent, "end", iid=str(asset["id"]), text=asset["name"],
                             values=(types[asset["id"]], f"{asset['size']:,}",
                                     "Modified" if self.project and self.asset_modified(asset["id"]) else self.can_do(asset)))
        for key, title, note, opened, _ in EP12_SCENE_GROUPS:
            members = by_group.get(key, [])
            if not members:
                continue
            iid = "sgr" + key
            self.scene_groups[iid] = ("group", key)
            self.tree.insert("", "end", iid=iid, text=f"{title} ({len(members)})", values=(note, "", ""), open=opened or bool(query))
            floors = [f for f in EP12_SCENE_FLOORS if f[0] == key and by_floor.get(f[1])]
            if len(floors) < 2:
                for asset in members:
                    add(iid, asset)
                continue
            for floor in floors:
                sub = f"sgf{floor[1]}"
                self.scene_groups[sub] = ("floor", floor[1])
                files = by_floor[floor[1]]
                maps = ", ".join(m for m in floor[3:] if m)
                self.tree.insert(iid, "end", iid=sub, text=f"{floor[2]} ({len(files)})", values=(maps, "", ""), open=bool(query))
                for asset in files:
                    add(sub, asset)

    def list_custom_cities(self, parent, add, files, query):
        """Scenes tab: the city scenes this project adds (new_cities: Chapter window > City scene), under "Custom cities"
        in City scenes, one node per scene with its files and the chapters that load it, then caelum_cities.txt."""
        from . import new_cities
        try:
            scenes, chapters = new_cities.load(self.project)
        except FormatError:
            scenes, chapters = {}, {}
        sub = "sgrcities"
        self.scene_groups[sub] = ("cities", None)
        self.tree.insert(parent, 0, iid=sub, text=f"Custom cities ({len(scenes)})",
                         values=("Added by this project (New City…)", "", ""), open=True)
        for stem, template in sorted(scenes.items()):
            row = f"sgc{stem}"
            self.scene_groups[row] = ("city", stem)
            used = ", ".join(f"{'Hunters' if side == 'H' else 'Arkz'} {n}" for (side, n), s in sorted(chapters.items()) if s == stem)
            self.tree.insert(sub, "end", iid=row, text=stem,
                             values=(f"copy of {new_cities.TEMPLATES[template]}; chapters {used}" if used
                                     else f"copy of {new_cities.TEMPLATES[template]}; no chapter yet", "", ""),
                             open=bool(query))
            for asset in files:
                found = new_cities.city_of(asset["name"])
                if found and found[0].lower() == stem.lower():add(row, asset)
        for asset in files:
            if asset["name"] == new_cities.SPEC:add(sub, asset)

    def list_custom_stages(self, parent, add):
        """Scenes tab: the stages New Scene… made (stage 10 MapMan, stage 16 n_map_13), under "Custom stages" in Battle
        scenes, one node per stage with its Scenes-tab files and caelum_new_scenes.json."""
        from . import new_scenes
        try:
            made = new_scenes.present(self.project)
        except FormatError:
            made = {}
        spec = new_scenes.spec_asset(self.project)
        files = [a for a in self.report["assets"][self.project.disc_count:]
                 if a["category"] == "Scenes" and self.project.new_file_present(a["id"])
                 and (new_scenes.slot_of(a["name"]) or a["name"] == new_scenes.SPEC)]
        if not made and not files:
            return
        sub = "sgrstages"
        self.scene_groups[sub] = ("stages", None)
        self.tree.insert(parent, 0, iid=sub, text=f"Custom stages ({len(made)})", values=("added by this project (New Scene…)", "", ""), open=True)
        for stage, template in sorted(made.items()):
            row = f"sgs{stage}"
            self.scene_groups[row] = ("stage", stage)
            self.tree.insert(sub, "end", iid=row, text=f"Stage {stage}: {new_scenes.SLOTS[stage]}", values=(f"copy of {template}", "", ""), open=False)
            for a in files:
                found = new_scenes.slot_of(a["name"])
                if found and found[0] == stage:add(row, a)
        if spec is not None and any(a["id"] == spec["id"] for a in files):
            add(sub, spec)

    def show_scene_group(self, iid):
        from .asset_info import SCENE_GROUPS
        from . import new_lobbies
        what, key = self.scene_groups.get(iid, (None, None))
        self.selected = None;self.selected_npc = None
        self.orbit.load({})
        if what in ("cities", "city"):
            from . import new_cities
            try:
                scenes, chapters = new_cities.load(self.project) if self.project else ({}, {})
            except FormatError as error:
                scenes, chapters = {}, {};self.status.set(str(error))
            if what == "cities":
                self.write_details("Custom cities: city scenes this project adds with New City…. Each starts as a copy of a "
                                   "stock city's scene files (map_city03, map_city04, ...); edit them here like any scene. A "
                                   "story chapter loads one in place of its own city when its Chapter window (Quests tab) "
                                   "chooses it under City scene; the chapter's lights, music, objects and NPCs stay those of its "
                                   "own city. caelum_cities.txt, which the modpack carries, lists the choices for Caelum.")
            else:
                used = [f"{'Hunters' if side == 'H' else 'Arkz'} chapter {n}" for (side, n), s in sorted(chapters.items()) if s == key]
                template = scenes.get(key)
                self.write_details(
                    f"City scene {key}: a copy of {new_cities.TEMPLATES.get(template, '?')} "
                    f"({new_cities.TEMPLATE_LABELS.get(template, '?')}).\n"
                    f"Scene files: Scene/{key}.gvm, _00n.rel, _00c.rel, _00.tam, _00i.bin, _00s.gj, _00s.gvm\n"
                    f"Loaded by: {', '.join(used) if used else 'no chapter yet'}\n\n"
                    "Choose it for a chapter in its Chapter window (Quests tab, City scene); remove it with New City… "
                    "(Welcome page).")
            self.show_related(None)
            self.update_controls()
            return
        if what in ("stages", "stage"):
            from . import new_scenes
            made = new_scenes.present(self.project) if self.project else {}
            if what == "stages":
                self.write_details("Custom stages: the battle stages this project adds (New Scene…) in the game's two free "
                                   "stage slots (10 and 16). Each is a copy of a stock stage's files; edit them here like any "
                                   "scene. Battles reach a stage through their map (Stages… or New Scene…'s Battles step).")
            else:
                self.write_details(f"Stage {key} ({new_scenes.SLOTS[key]}): a copy of {made.get(key, '?')}. Its files are "
                                   "listed here; its light and fog records and the maps fought on it are in Stages…. "
                                   "Remove it or change its battles with New Scene… (Welcome page).")
            self.show_related(None)
            self.update_controls()
            return
        if what == "floor":   # Episode I&II: a floor of an area group
            from .asset_info import EP12_SCENE_FLOORS
            floor = next(f for f in EP12_SCENE_FLOORS if f[1] == key)
            about = (f"{floor[2]}: area {floor[1]} of the game's scene tables, map {floor[3]} (Ultimate: {floor[4]})."
                     if floor[4] else f"{floor[2]}: area {floor[1]} of the game's scene tables, map {floor[3]}.")
            self.write_details(about + "\n\n"
                               "Each layout variant (_00, _01, ...) has its own render file (n.rel), collision (c.rel), "
                               "routes (r.rel) and effect files; select a render file to preview or export it.")
        elif what == "group":
            from .asset_info import EP12_SCENE_GROUPS
            groups = EP12_SCENE_GROUPS if game_profiles.is_ep12(self.report) else SCENE_GROUPS
            about = next((g for g in groups if g[0] == key), None)
            self.write_details(about[4] if about else "")
        else:
            try:
                lobbies = new_lobbies.load(self.project) if self.project else {}
            except FormatError as error:
                lobbies, broken = {}, str(error)
            else:
                broken = ""
            if what == "custom":
                text = ("Custom lobbies: online card lobbies after the game's 20, added by this project with New Lobby…. "
                        "Each starts as a copy of a stock card lobby's scene files (map_cardlobby06 for lobby 20, and so on); "
                        "edit them here like any scene. Its teleporter name and the scene stem are in caelum_lobbies.txt, which "
                        "the modpack carries.\n\n"
                        "Caelum shows a custom lobby only on a server that lists it: on Teaserv, put the pack in "
                        "system/caelum-modpacks.txt and these lines in system/caelum-lobbies.txt (numbers from 20 without gaps):\n\n"
                        + (new_lobbies.server_lines(lobbies) or "(no custom lobbies yet)\n"))
                gaps = new_lobbies.gaps(lobbies)
                if gaps:
                    text += ("\nLobby numbers " + ", ".join(map(str, gaps)) + " are free: Teaserv needs the numbers without "
                             "gaps, so New Lobby fills them first.\n")
                if broken:
                    text += "\n" + broken
            else:
                stem, base, name = lobbies.get(key, ("?", 15, "?"))
                text = (f"Lobby {key}: {name}\n"
                        f"Scene files: Scene/{stem}n.rel, c.rel, .gvm, .tam, s.gj, s.gvm, s.njm (copies of card lobby "
                        f"{base - 14:02d}, {new_lobbies.TEMPLATES.get(base, '?')})\n"
                        f"Object set (teleporters, counters, tables): card lobby {base - 14:02d}'s\n"
                        f"Room banner in game: C{key - 14}; card-lobby music, menu and fog\n\n"
                        f"Teaserv line (system/caelum-lobbies.txt): {key} {name}\n\n"
                        "Use Rename Lobby… to change its name. To remove it, use New Lobby… (Welcome page).")
            self.write_details(text)
        self.show_related(None)
        self.update_controls()

    def show_character_group(self, iid):
        from .asset_info import CHARACTER_GROUPS, UNUSED_CHARACTER_GROUPS
        key, family = self.character_groups.get(iid, (None, None))
        about = next((g for g in CHARACTER_GROUPS if g[0] == key), None)
        self.selected = None;self.selected_npc = None
        self.orbit.load({})
        if about is not None:
            text = about[4]
            if family:
                files = sorted({self.report["assets"][int(i)]["locator"][0]["path"] for i in self.tree.get_children(iid)})
                text = f"Unused {dict(UNUSED_CHARACTER_GROUPS)[family].lower()}: {len(files)} disc files the game never loads.\n\n" + text
            self.write_details(text)
        self.show_related(None)
        self.update_controls()

    def show_parameter_group(self, iid):
        from .asset_info import PARAMETER_GROUPS, EP12_PARAMETER_GROUPS
        key = self.parameter_groups.get(iid)
        groups = EP12_PARAMETER_GROUPS if game_profiles.is_ep12(self.report) else PARAMETER_GROUPS
        about = next((g for g in groups if g[0] == key), None)
        self.selected = None;self.selected_npc = None
        self.orbit.load({})
        if about is not None:
            self.write_details(about[4])
        self.show_related(None)
        self.update_controls()

    # ---- card models: Creatures and Items tabs, card rows in Cards (card_models) ----
    def card_model_catalog(self):
        """card_models.catalog for the open report, built once in the worker (None until ready)."""
        if self.card_models is not None or self.card_models_error:
            return self.card_models
        if self.card_models_building is not self.report:
            report = self.card_models_building = self.report
            from . import card_models, ep12_models
            # Episode I&II: the enemies' and items' models in card form (ep12_models); both read every model file,
            # so never on the UI thread
            build = ep12_models.card_catalog if game_profiles.is_ep12(report) else card_models.catalog
            def work():
                try:
                    self.events.put(("card_models", self.generation, (report, build(report))))
                except Exception as error:
                    self.events.put(("card_models_error", self.generation, (report, str(error))))
            self.preview_pool.submit(work)
        return None

    def is_card_model(self, asset_id):
        """A creature or item card's model (drawn with culling off in game; faces follow their normals)."""
        return bool(self.card_models) and asset_id in (self.card_models.get("by_model") or {})

    def is_object_model(self, asset_id):
        """Card models and Props-tab models: previewed double-sided with every face turned to its vertex normals.
        The game draws city / lobby props with culling off (Frame_End 800FC81C turns it off each frame; the object
        Render functions never turn it on) and their windings are mixed (61% of the city props' triangles face
        against their normals); battle-stage prop components draw with back culling on (Render_CullBackOn 8009EC04 in
        e.g. StageComp_SEProp_Render 802E2984), but whole models there face against their normals (Unguis Lapis,
        Tower of Caelum), so the normals are the reliable outside.
        Characters-tab models too (2026-11-09): the only renders that turn culling on (callers of GXSetCullMode /
        Render_CullBackOn 8009EC04 / Gfx_SetCullFront 8009EBE0) are battle-stage components and TScene stage flags,
        the lobby soccer ball, TActiveSlotHost, the Ra-Foie blast and the slime / R-boss figures; players, NPCs,
        enemies and effects draw unculled. 1,634 of the tab's 2,585 models have triangles wound against their normals
        (bm7_s_paa_body 56%, bm4_ps_mar_body 29%; me5p01_y_all 0%), which a culled preview showed as holes."""
        if self.report and 0 <= asset_id < len(self.report["assets"]):
            asset = self.report["assets"][asset_id]
            from .props import player_prop_file
            if asset["kind"] == "Ninja model" and (asset["category"] == "Characters" or player_prop_file(asset)):
                return True
        return self.is_card_model(asset_id) or self.prop_row(asset_id) is not None

    def card_model_of(self, asset, tab):
        """The creature / item row whose model this asset is (first card using it), else None."""
        users = ((self.card_models or {}).get("by_model") or {}).get(asset["id"]) if self.card_models else None
        card = next((c for t, c in users or () if t == tab), None)
        return self.card_model_row(tab, card) if card is not None else None

    def card_of_model(self, asset_id):
        """(tab, card) of the selected card row when it shows this model, else the first card using the model."""
        chosen = getattr(self, "selected_card", None)
        if chosen and self.card_model_row(*chosen) and self.card_model_row(*chosen).get("model") == asset_id:
            return chosen
        users = ((self.card_models or {}).get("by_model") or {}).get(asset_id) or []
        return users[0] if users else None

    def item_is_animated(self, asset):
        row = self.card_model_of(asset, "Items")
        if not row or row.get("format") != "nj":
            return False
        cache = self.__dict__.setdefault("item_animated_cache", {})
        if row["model"] not in cache:
            from . import card_replacement
            try:cache[row["model"]] = card_replacement.item_animated(self.report, row)
            except Exception:cache[row["model"]] = False
        return cache[row["model"]]

    def export_item_gltf(self, tab, card):
        """An item card's model: the dialog with "Include animations" (only the four animated items have one)."""
        from . import card_models, card_replacement, gltf_dialog
        row = self.card_model_row(tab, card)
        title = card_models.title(self.card_models["names"], card)
        animated = self.item_is_animated(self.report["assets"][row["model"]])
        stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in title.split("· ", 1)[-1]) or "item"
        folder = Path(getattr(self, "gltf_folder", None) or Path.home())
        answer = gltf_dialog.ask(self.root, "Export item as glTF", "save", str(folder / (stem + ".glb")),
                                 include=getattr(self, "include_animations", True) and animated, available=animated,
                                 note="" if animated else "This item has no animations in the game files: the file holds its model and textures.")
        if not answer:
            return
        path, include = answer
        if animated:
            self.include_animations = include
        self.gltf_folder = str(Path(path).parent)
        report, project = self.report, self.project
        self.status.set(f"Exporting {title}…")
        def work():
            try:
                glb, info = card_replacement.export_item(report, project, row, title, motions=include)
                Path(path).write_bytes(glb)
                self.events.put(("character_gltf" if include else "gltf", self.generation, (path, info)))
            except Exception as error:
                self.events.put(("gltf_error", self.generation, str(error)))
        self.preview_pool.submit(work)

    def import_card_motions(self):
        """Import Creature / Item glTF…: edited animations back into the creature's motion files or the item model."""
        if self.selected is None or self.card_models is None or not self.project:
            return
        found = self.card_of_model(self.selected)
        if not found:
            return
        from . import card_models, card_replacement, gltf_dialog
        tab, card = found;row = self.card_model_row(tab, card)
        title = card_models.title(self.card_models["names"], card)
        what = "creature" if tab == "Creatures" else "item"
        answer = gltf_dialog.ask(self.root, f"Import {what} glTF", "open", str(Path(getattr(self, "gltf_folder", None) or Path.home())) + "/",
                                 include=getattr(self, "include_animations", True),
                                 note=f"Brings back the {what}'s animations. To change the model itself, use Replace → "
                                      f"{'Creature' if tab == 'Creatures' else 'Item'} Model from GLB….")
        if not answer:
            return
        path, include = answer
        self.include_animations = include;self.gltf_folder = str(Path(path).parent)
        if not include:
            messagebox.showinfo(f"Import {what} glTF", "\"Include animations\" is off, so nothing is imported: this import only "
                                "brings back animations. Nothing was changed.")
            return
        report, project, events, generation = self.report, self.project, self.events, self.generation
        self.status.set(f"Reading the animations of {title}…")
        def work():
            try:
                data = Path(path).read_bytes()
                plan = (card_replacement.plan_creature_motions(report, row, data, project, title) if tab == "Creatures" else
                        card_replacement.plan_item_motions(report, row, data, project, title))
                plan["tab"], plan["card"] = tab, card
                events.put(("card_replace", generation, (project, report, plan)))
            except Exception as error:
                events.put(("card_replace_error", generation, str(error)))
        self.preview_pool.submit(work)

    def import_creature(self):
        """Import Creature GLB…: a creature card's model back from Blender. When the GLB's meshes, materials and images are
        those of a fresh Export Creature glTF…, only the edited animations are written (card_replacement
        plan_creature_motions); otherwise the model is rebuilt on the creature's skeleton (plan_creature, chunk models),
        with the edited animations when "Include animations" is ticked. One Undo step."""
        if self.custom_row(("creature",)) is not None:
            return self.import_custom_creature()
        if self.selected is None or self.card_models is None or not self.project:
            return
        found = self.card_of_model(self.selected)
        if not found or found[0] != "Creatures":
            return
        from . import card_models, card_replacement, gltf_dialog, scene_import
        tab, card = found;row = self.card_model_row(tab, card)
        title = card_models.title(self.card_models["names"], card)
        replaceable = row.get("format") == "nj"
        answer = gltf_dialog.ask(self.root, f"Import {title}", "open", str(Path(getattr(self, "gltf_folder", None) or Path.home())) + "/",
                                 include=getattr(self, "include_animations", True),
                                 note=("The creature from Export Creature glTF…: a changed model must stay skinned to its skeleton. With the "
                                       "box ticked, animations you edited are written too. What you did not change stays as it is.")
                                      if replaceable else "Brings back the creature's animations (this model is not rebuilt).")
        if not answer:
            return
        path, include = answer
        self.include_animations = include;self.gltf_folder = str(Path(path).parent)
        report, project, events, generation = self.report, self.project, self.events, self.generation
        reader = scene_import.Reader(report, project)
        self.status.set(f"Reading {title}…")
        def work():
            try:
                data = Path(path).read_bytes()
                same = True
                if replaceable:
                    from .scene_sky import geometry_key
                    fresh, _ = card_replacement.export_creature(report, project, row, title, motions=False)
                    same = geometry_key(data) == geometry_key(fresh)
                if same:
                    if not include:raise FormatError('"Include animations" is off and the model is the creature as it is: nothing to import')
                    plan = card_replacement.plan_creature_motions(report, row, data, project, title)
                else:
                    plan = card_replacement.plan_creature(report, row, data, reader, title, animations=include, project=project)
                plan["tab"], plan["card"] = tab, card
                events.put(("card_replace", generation, (project, report, plan)))
            except Exception as error:
                events.put(("card_replace_error", generation, str(error)))
        self.preview_pool.submit(work)

    def export_creature(self):
        if self.custom_row(("creature",)) is not None:
            return self.export_custom_creature()
        if self.selected is None or self.card_models is None:
            return
        found = self.card_of_model(self.selected)
        if not found or found[0] != "Creatures":
            return
        from . import card_models, card_replacement, gltf_dialog
        tab, card = found;row = self.card_model_row(tab, card)
        title = card_models.title(self.card_models["names"], card)
        stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in title.split("· ", 1)[-1]) or "creature"
        folder = Path(getattr(self, "gltf_folder", None) or Path.home())
        answer = gltf_dialog.ask(self.root, "Export creature as skinned glTF", "save", str(folder / (stem + ".glb")),
                                 include=getattr(self, "include_animations", True))
        if not answer:
            return
        path, self.include_animations = answer
        self.gltf_folder = str(Path(path).parent)
        report, project, include = self.report, self.project, self.include_animations
        self.status.set(f"Exporting {title}…")
        def work():
            try:
                glb, info = card_replacement.export_creature(report, project, row, title, motions=include)
                Path(path).write_bytes(glb)
                self.events.put(("character_gltf", self.generation, (path, info)))
            except Exception as error:
                self.events.put(("gltf_error", self.generation, str(error)))
        self.preview_pool.submit(work)

    def replace_card_model(self):
        """Replace a creature or item card's model (card_replacement): reviewed, then one Undo step."""
        if self.selected is None or self.card_models is None or not self.project:
            return
        found = self.card_of_model(self.selected)
        if not found:
            return
        from . import card_models, card_replacement, scene_import
        tab, card = found;row = self.card_model_row(tab, card)
        title = card_models.title(self.card_models["names"], card)
        from . import gltf_dialog
        creature = tab == "Creatures"
        answer = gltf_dialog.ask(self.root, f"Replacement model for {title}", "open",
                                 str(Path(getattr(self, "gltf_folder", None) or Path.home())) + "/",
                                 include=getattr(self, "include_animations", True) if creature else False, available=creature,
                                 note=("A model skinned to the creature's exported skeleton (Export Creature glTF…). With the box "
                                       "ticked, animations you edited in the same file are written too.") if creature else
                                      "Item models are replaced without animations (the replaceable items have none).")
        if not answer:
            return
        path, include = answer
        if creature:
            self.include_animations = include
        self.gltf_folder = str(Path(path).parent)
        report, project, events, generation = self.report, self.project, self.events, self.generation
        reader = scene_import.Reader(report, project)
        self.status.set(f"Building the replacement model for {title}…")
        def work():
            try:
                data = Path(path).read_bytes()
                plan = (card_replacement.plan_creature(report, row, data, reader, title, animations=include, project=project)
                        if tab == "Creatures" else card_replacement.plan_item(report, row, data, reader, title))
                plan["tab"], plan["card"] = tab, card
                events.put(("card_replace", generation, (project, report, plan)))
            except Exception as error:
                events.put(("card_replace_error", generation, str(error)))
        self.preview_pool.submit(work)

    def confirm_card_motions(self, plan):
        from . import card_replacement
        title = "Import Creature GLB" if plan["tab"] == "Creatures" else "Import Item glTF"
        if plan["refusals"]:
            messagebox.showerror(title, "These animations cannot be written:\n\n" + "\n".join("• " + r for r in plan["refusals"][:10]))
            return
        if not plan["files"]:
            messagebox.showinfo(title, ("No animations in this file: export with \"Include animations\" ticked. " if not plan["animations"] else
                                        f"No changes: the file's {plan['animations']} animation(s) match the game's motions. ") + "Nothing was changed.")
            return
        lines = [f"Write the edited animations of {plan['card_title']}:", ""]
        lines += [f"• {name}: {joints} bone(s) changed, {frames} frames" for _, name, joints, frames in plan["rows"][:16]]
        lines += ["", "Files: " + ", ".join(f["asset_name"] for f in plan["files"][:6]), "",
                  "Bones you did not change keep the game's keys exactly. One Undo step. Apply?"]
        if not messagebox.askyesno(title, "\n".join(lines)):
            return
        try:
            card_replacement.apply(self.project, plan)
            self.project_changed();self.refresh();self.go_to_card_model(plan["tab"], plan["card"])
            self.status.set(f"Wrote {len(plan['files'])} edited motion file(s) of {plan['card_title']}. Save the project and build the modpack.")
        except Exception as error:
            messagebox.showerror(title, str(error))

    def confirm_card_replace(self, plan):
        from . import card_models, card_replacement
        if plan["kind"] == "creature_motions":
            return self.confirm_card_motions(plan)
        names = self.card_models["names"]
        others = [card_models.title(names, c) for t, c in self.card_models["by_model"].get(plan["model"], []) if c != plan["card"]]
        lines = [f"Replace the model of {plan['card_title']}:", "",
                 f"• {plan['model_name']}: {plan['triangles']:,} triangles (stock {plan['stock_triangles']:,}), {plan['materials']} material(s)",
                 f"• {plan['bank_name']}: {plan['textures_added']} new texture(s)" if plan["textures_added"] else f"• {plan['bank_name']}: unchanged (stock textures reused)"]
        if plan["kind"] == "item":
            limit = card_replacement.ITEM_SLOT if plan['slot_bytes'] <= card_replacement.ITEM_SLOT else card_replacement.CAELUM_ITEM_SLOT
            lines.append(f"• In game it takes {plan['slot_bytes']:,} of the {limit:,} bytes an item model may use"
                         + ("" if limit == card_replacement.ITEM_SLOT else " (Caelum's larger item limits)"))
            if plan.get("kept_models"):lines.append(f"• Its other {plan['kept_models']} model part(s) (blade, effects) stay as they are")
        if others:
            lines += ["", "Also changes (same model): " + ", ".join(others[:10])]
        if plan.get("users"):
            lines += ["", "Other files that load the same texture file: " + ", ".join(plan["users"][:8])]
        if plan["notes"]:
            lines += ["", "Notes:"] + ["• " + n for n in plan["notes"][:8]]
        if plan.get("motion_refusals"):
            lines += ["", "These animations cannot be written (fix them or untick \"Include animations\"):"] + ["• " + r for r in plan["motion_refusals"][:6]]
        elif plan.get("motion_rows"):
            lines += ["", "Edited animations written too:"] + [f"• {name}: {joints} bone(s), {frames} frames" for _, name, joints, frames in plan["motion_rows"][:10]]
        lines += ["", ("The model keeps the creature's skeleton, so its motions still play. " if plan["kind"] == "creature" else "") + "One Undo step. Apply?"]
        title = "Import Creature GLB" if plan["kind"] == "creature" else "Replace Item Model"
        if not messagebox.askyesno(title, "\n".join(lines)):
            return
        try:
            card_replacement.apply(self.project, plan)
            self.project_changed();self.refresh()
            self.go_to_card_model(plan["tab"], plan["card"])
            self.status.set(f"Replaced the model of {plan['card_title']}. Save the project and build the modpack.")
        except Exception as error:
            messagebox.showerror(title, str(error))

    def card_model_row(self, tab, card):
        catalog = self.card_models or {}
        return (catalog.get("creatures" if tab == "Creatures" else "items") or {}).get(card)

    def list_card_models(self, tab, query):
        if game_profiles.is_ep12(self.report):   # Episode I&II: the enemies' and items' models (ep12_models)
            return self.list_ep12_models(tab, query)
        catalog = self.card_model_catalog()
        if catalog is None:
            self.count.set("")
            self.write_details(self.card_models_error and f"Card models unavailable: {self.card_models_error}" or
                               "Working out which model each card uses, from the game's own tables…")
            return
        from . import card_models
        names = card_models.card_names(self.report, self.project)
        rows = catalog["creatures" if tab == "Creatures" else "items"]
        prefix = "crm" if tab == "Creatures" else "itm"
        shown = 0
        if tab == "Creatures":   # this project's new creature cards first: their own model and sounds (custom_cards)
            from . import custom_cards
            custom = custom_cards.creature_cards(self.project)
            if custom:
                group = self.tree.insert("", "end", iid="grpccr", text=f"Custom Creatures ({len(custom)})",
                                         values=("this project's new creature cards", "", ""), open=True)
                for record in custom:
                    title = f"#{record['id']:03d} {record.get('name_en', '')}"
                    values = (f"New creature · based on {card_models.title(names, record['base'])} · {custom_cards.model_text(record)}",
                              "", "Modified" if record.get("skin") else "Import, Export")
                    if query and query not in (title + " " + " ".join(values)).lower():
                        continue
                    self.tree.insert(group, "end", iid=f"ccr{record['id']}", text=title, values=values)
                    shown += 1
        for card in sorted(rows):
            row = rows[card];title = card_models.title(names, card)
            model = self.report["assets"][row["model"]]["name"] if row.get("model") is not None else "(no model)"
            size = f"{self.report['assets'][row['model']]['size']:,}" if row.get("model") is not None else ""
            offer = (("Modified" if self.asset_modified(row["model"]) else self.can_do(self.report["assets"][row["model"]]))
                     if row.get("model") is not None else "Nothing (no model)")
            if tab == "Creatures":
                files = [self.report["assets"][f]["name"] for f in row["model_files"]]
                kind = names.get(card, ("", "Creature"))[1]
                values = (f"{kind} · {', '.join(files)}", size, offer)
            else:
                files = [model]
                values = (f"{card_models.ITEM_KIND[row['kind']]} · {model}", size, offer)
            if query and query not in (title + " " + " ".join(files) + " " + " ".join(values)).lower():
                continue
            self.tree.insert("", "end", iid=f"{prefix}{card}", text=title, values=values)
            shown += 1
        what = "creature and boss" if tab == "Creatures" else "item"
        self.count.set(f"{shown:,} {what} cards")
        self.write_details(
            ("Creatures: every creature and boss card's battle model. The game picks it per card in the creature's own "
             "figure code (figure table 0x80473130); a model can serve several cards (Booma, Gobooma and Gigobooma share "
             "their motions). Select a card to preview its model; Related opens the card in Cards and the model, motion "
             "and texture files.") if tab == "Creatures" else
            ("Items: the weapon, shield or mag model a card puts in the story character's hands. The game finds the card in its "
             "equip tables and loads the item's model from ItemModel.afs and its textures from ItemTexture.afs (members picked "
             "through ItemPMT). Select a card to preview its model; Related opens the card in Cards and the files."))

    def ep12_models(self):
        """ep12_models.catalog of the open Episode I&II disc (built once per catalog), else None with the reason kept."""
        from . import ep12_models
        try:
            self.ep12_models_error = None
            return ep12_models.catalog(self.report)
        except Exception as error:
            self.ep12_models_error = str(error)
            return None

    def list_ep12_models(self, tab, query):
        """Episode I&II Creatures (one row per enemy archive: normal, Ultimate, split-screen, event) and Items (every
        weapon, shield and mag of ItemPMT with a model), iids e2c<n> / e2i<n>."""
        catalog = self.ep12_models()
        if catalog is None:
            self.count.set("");self.write_details(f"Models unavailable: {self.ep12_models_error}");return
        assets = self.report["assets"];shown = 0
        if tab == "Creatures":
            groups = {}
            for n, row in enumerate(catalog["creatures"]):
                model = assets[row["model"]]
                archive = assets[row["archive"]]
                where = archive["name"] + (f" (in {assets[archive['parent']]['name']})" if archive.get("parent") is not None else "")
                values = (f"{row['variant']} · {where}", f"{model['size']:,}",
                          "Modified" if self.asset_modified(row["model"]) else self.can_do(model))
                if query and query not in (row["name"] + " " + " ".join(values)).lower():
                    continue
                if row["name"] not in groups:
                    groups[row["name"]] = self.tree.insert("", "end", iid=f"e2g{len(groups)}", text=row["name"], open=bool(query),
                                                           values=("", "", ""))
                self.tree.insert(groups[row["name"]], "end", iid=f"e2c{n}", text=f"{row['name']} · {row['variant']}", values=values)
                shown += 1
            self.count.set(f"{shown:,} creature models ({len(groups)} creatures)")
            self.write_details("Creatures (Episode I&II): every enemy and boss model, from the BML archive each enemy's "
                               "own code loads (pso-decomp): the normal archive, the Ultimate one (difficulty Ultimate), "
                               "the split-screen one (Episode II) and the online event Rappies. Archives inside an area's "
                               "GSL are read from there, as the game does. Select one to preview it with its textures "
                               "and motions; Export glTF… writes it with its motions.")
            return
        groups = {}
        for n, row in enumerate(catalog["items"]):
            if row["model"] is None:
                continue
            model = assets[row["model"]]
            title = f"{row['key']} · {row['name'] or '(no name)'}"
            values = (f"{row['kind']} · ItemModel.afs #{row['model_index']}", f"{model['size']:,}",
                      "Modified" if self.asset_modified(row["model"]) else self.can_do(model))
            if query and query not in (title + " " + " ".join(values)).lower():
                continue
            if row["kind"] not in groups:
                groups[row["kind"]] = self.tree.insert("", "end", iid=f"e2k{row['kind']}", text=row["kind"] + "s", open=bool(query),
                                                       values=("", "", ""))
            self.tree.insert(groups[row["kind"]], "end", iid=f"e2i{n}", text=title, values=values)
            shown += 1
        self.count.set(f"{shown:,} item models")
        self.write_details("Items (Episode I&II): every weapon, shield and mag with a model, from ItemPMT: its record's "
                           "model and texture numbers pick a member of ItemModel.afs and of ItemTexture.afs (pso-decomp "
                           "TItemLoad.cpp). Frames and units have no model. Names are the game's own (TextEnglish). "
                           "Select one to preview it; Export glTF… writes it.")

    def show_ep12_model(self, tab, index):
        """Details, Related and preview of an Episode I&II creature or item model (the model becomes the selection,
        so Preview 3D and Export glTF… act on it)."""
        catalog = self.ep12_models()
        self.related_list.delete(0, "end");self.related_targets = []
        if catalog is None:
            return
        assets = self.report["assets"];self.card_banks = {};self.card_bank_motions = set()
        if tab == "Creatures":
            row = catalog["creatures"][index]
            archive = assets[row["archive"]]
            fields = [("Creature", row["name"]), ("Archive", f"{archive['name']} ({row['variant']})" +
                      (f", inside {assets[archive['parent']]['name']}" if archive.get("parent") is not None else "")),
                      ("Model", assets[row["model"]]["name"]), ("Motions", f"{row['motions']} in the archive")]
            if row["parts"]:
                fields.append(("Other models", ", ".join(assets[m]["name"] for m in row["parts"][:10])))
            if row["extra"]:
                fields.append(("Extra textures", ", ".join(assets[t]["name"] for t in row["extra"]) +
                               " (loaded by name by the enemy's code: rare and Ultimate looks)"))
            self.related_list.insert("end", f"Archive:  {archive['name']}");self.related_targets.append(archive["id"])
            for m in row["parts"][:16]:
                self.related_list.insert("end", f"Model:  {assets[m]['name']}");self.related_targets.append(m)
            for t in row["textures"][:4] + row["extra"]:
                self.related_list.insert("end", f"Textures:  {assets[t]['name']}");self.related_targets.append(t)
        else:
            row = catalog["items"][index]
            fields = [("Item", f"{row['name'] or '(no name)'} ({row['kind']}, item code {row['key']})"),
                      ("Model", f"ItemModel.afs #{row['model_index']}: {assets[row['model']]['name']}"),
                      ("Textures", f"ItemTexture.afs #{row['texture_index']}: {assets[row['texture']]['name']}" if row["texture"] is not None else "none")]
            self.related_list.insert("end", f"Model:  {assets[row['model']]['name']}");self.related_targets.append(row["model"])
            if row["texture"] is not None:
                self.related_list.insert("end", f"Textures:  {assets[row['texture']]['name']}");self.related_targets.append(row["texture"])
                self.card_banks[row["model"]] = ([row["texture"]], True)   # (names blanked: bound by position)
                self.card_bank_motions.add(row["model"])
        fields.append(("Working with it", "Preview 3D and Export glTF… act on the model; edit its textures in the "
                       "Textures tab (or Related). The Related list opens each file."))
        self.show_fields(fields)
        self.card_model_catalog()   # the card form the creature and item imports read (card_of_model)
        self.selected = row["model"];self.selected_card = (tab, ("e2c" if tab == "Creatures" else "e2i") + str(index))
        self.update_controls()
        self.schedule_auto_preview(self.preview)

    def show_card_model(self, tab, card):
        """Details, Related and preview of one card's model (the model asset becomes the selection, so Preview 3D and
        Export glTF… act on it)."""
        from . import card_models
        row = self.card_model_row(tab, card)
        names = card_models.card_names(self.report, self.project)
        self.related_list.delete(0, "end");self.related_targets = []
        if row is None:
            self.write_details("No model known for this card.");return
        assets = self.report["assets"]
        self.related_list.insert("end", f"Card:  {card_models.title(names, card)}");self.related_targets.append(("card", card))
        shared = [(t, c) for t, c in self.card_models["by_model"].get(row.get("model"), []) if (t, c) != (tab, card)]
        fields = [("Card", card_models.title(names, card) + f" ({names.get(card, ('', '?'))[1]})")]
        self.card_banks = {};self.card_bank_motions = set()
        if tab == "Creatures":
            fields += [("Figure class", row["class"]),
                       ("Model files", ", ".join(assets[f]["name"] for f in row["model_files"])),
                       ("Motions", assets[row["motions"]]["name"] if row.get("motions") is not None else "in the model file")]
            for f in row["model_files"]:
                self.related_list.insert("end", f"Model file:  {assets[f]['name']}");self.related_targets.append(f)
            if row.get("motions") is not None:
                self.related_list.insert("end", f"Motion file:  {assets[row['motions']]['name']}");self.related_targets.append(row["motions"])
            if row.get("model") is not None:
                from . import model_export
                banks, _ = model_export.candidate_banks(assets, assets[row["model"]])
                if not banks and row.get("textures") is not None:   # a bank the figure class loads by name (R boss)
                    banks = [assets[row["textures"]]];self.card_banks[row["model"]] = ([row["textures"]], True)   # no texture names: bound by position
                    self.card_bank_motions.add(row["model"])   # a creature keeps its animation picker (r_boss_vn.nj)
                for b in banks[:4]:
                    self.related_list.insert("end", f"Textures:  {b['name']}");self.related_targets.append(b["id"])
                if banks:fields.append(("Textures", ", ".join(b["name"] for b in banks[:4])))
                if row.get("parts"):
                    fields.append(("Other model parts", ", ".join(assets[m]["name"] for m in row["parts"][:8]) +
                                   " (attached or drawn as effects by the figure's code; select them in Related)"))
                    for m in row["parts"][:12]:
                        self.related_list.insert("end", f"Model part:  {assets[m]['name']}");self.related_targets.append(m)
        else:
            fields += [("Item", f"{card_models.ITEM_KIND[row['kind']]} (item code {row['item'][0]:02X} {row['item'][1]:02X} {row['item'][2]:02X})"),
                       ("Model", f"ItemModel.afs #{row['model_index']}: {assets[row['model']]['name']}" if row.get("model") is not None
                        else "none (ItemPMT gives this item no model)"),
                       ("Textures", f"ItemTexture.afs #{row['texture_index']}: {assets[row['texture']]['name']}" if row.get("texture") is not None
                        else (f"the card's own texture ({row['texture_index']:#x})" if row.get("texture_index") else ""))]
            if row.get("model") is not None:
                self.related_list.insert("end", f"Model:  {assets[row['model']]['name']} (ItemModel.afs #{row['model_index']})");self.related_targets.append(row["model"])
            if row.get("texture") is not None:
                self.related_list.insert("end", f"Textures:  {assets[row['texture']]['name']} (ItemTexture.afs #{row['texture_index']})");self.related_targets.append(row["texture"])
                if row.get("model") is not None:self.card_banks[row["model"]] = ([row["texture"]], True)
        if shared:
            fields.append(("Also used by", ", ".join(card_models.title(names, c) for _, c in shared[:12]) + (" …" if len(shared) > 12 else "")))
            for t, c in shared[:20]:
                self.related_list.insert("end", f"Same model:  {card_models.title(names, c)}");self.related_targets.append(("card_model", t, c))
        fields.append(("Working with it", "Preview 3D and Export glTF… act on the model; edits to its files change every card that "
                       "shares them. The Related list opens the card and each file."))
        self.show_fields(fields)
        self.selected = row.get("model");self.selected_card = (tab, card)
        self.update_controls()
        if self.selected is not None:
            self.schedule_auto_preview(self.preview)

    def list_cards(self, query):
        """One row per card (after the card files), with the model each creature / item card uses."""
        from . import card_models
        names = card_models.card_names(self.report, self.project)
        if not names:
            return
        catalog = self.card_model_catalog() or {}
        rows = [(card, card_models.title(names, card), names[card][1]) for card in sorted(names)]
        rows = [r for r in rows if not query or query in (r[1] + " " + r[2]).lower()]
        # One group per card type (the Type column: cards.TYPES order, then any other type the data holds).
        from .cards import TYPES
        kinds = [k for k in TYPES if any(r[2] == k for r in rows)] + sorted({r[2] for r in rows} - set(TYPES))
        group_of = {}
        for i, kind in enumerate(kinds):
            count = sum(1 for r in rows if r[2] == kind)
            group_of[kind] = f"grpcrd{i}"
            self.tree.insert("", "end", iid=group_of[kind], text=f"{kind} cards ({count})", open=True, values=("one row per card", "", ""))
        assets = self.count.get().split(" ", 1)[0]
        self.count.set(f"{assets} card files · {len(rows):,} cards")
        for card, title, kind in rows:
            model = ("creature model" if card in (catalog.get("creatures") or {}) else
                     "item model" if card in (catalog.get("items") or {}) else "")
            self.tree.insert(group_of[kind], "end", iid=f"crd{card}", text=title,
                             values=(kind + (f" · {model}" if model else ""), "", "Edit, Import, Export"))
        self.list_custom_cards(query, names)

    def list_custom_cards(self, query, names):
        """Cards tab: the project's new cards (New Card…) in a "Custom cards" group at the top, with the list file
        caelum_new_cards.json; one row per card (crn<id>)."""
        if self.project is None:
            return
        from . import new_cards
        try:
            made = new_cards.load(self.project)
        except FormatError:
            made = []
        spec = new_cards.spec_asset(self.project)
        spec_row = str(spec["id"]) if spec is not None and self.tree.exists(str(spec["id"])) else None
        shown = [c for c in made if not query or query in (f"#{c['id']} {c.get('name_en', '')} custom new").lower()]
        if not shown and spec_row is None and not made:
            return
        self.tree.insert("", 0, iid="grpcustom", text=f"Custom cards ({len(made)})", open=True,
                         values=("added by this project (New Card…)", "", ""))
        for c in shown:
            base = names.get(c["base"], (f"card {c['base']}", "?"))
            self.tree.insert("grpcustom", "end", iid=f"crn{c['id']}", text=f"#{c['id']:03d} {c.get('name_en', '')}",
                             values=(f"{base[1]} · new card, based on #{c['base']:03d} {base[0]}", "", "New Card… (Welcome page)"))
        if spec_row:
            self.tree.move(spec_row, "grpcustom", "end")

    def show_new_card(self, card_id):
        """Details of one of the project's new cards: what the wizard stored and the record the build makes."""
        from . import new_cards, cards, card_models
        card = next((c for c in new_cards.load(self.project) if c["id"] == card_id), None) if self.project else None
        self.related_list.delete(0, "end");self.related_targets = []
        if card is None:
            self.write_details("This new card is no longer in the project (Undo removed it).")
            return
        names = card_models.card_names(self.report, self.project)
        base = names.get(card["base"], (f"card {card['base']}", "?"))
        fields = [("Card", f"#{card['id']:03d} {card.get('name_en', '')} (new: added by this project)"),
                  ("Type", base[1]), ("Based on", f"#{card['base']:03d} {base[0]} (its battle figure, equip visual and assist "
                                                   "effect, unless a model or sounds of its own are set)"),
                  ("Short name", card.get("short_en", ""))]
        if card.get("name_jp"):fields.append(("Japanese name", card["name_jp"] + (f" / {card['short_jp']}" if card.get("short_jp") else "")))
        try:
            record = new_cards.make_record(new_cards.stock_table(self.project), card)
            values = cards.values(record)
            fields.append(("Stats", f"cost {values['cost']}, " + ", ".join(f"{k.upper()} {cards.stat_text(values[k])}" for k in ("hp", "ap", "tp", "mv"))))
            fields.append(("Rarity", str(record[new_cards.RARITY_AT])))
        except FormatError as error:
            fields.append(("Stats", f"cannot be read: {error}"))
        pages = (card.get("text") or {}).get("E")
        fields.append(("Text (English)", " / ".join(p.replace("\n", " ") for p in pages) if pages else "the base card's pages with the new name"))
        skin = card.get("skin")
        if skin:
            what = (f"imported {skin.get('title', 'model')}" if skin.get("files") else
                    f"the item model of card #{skin['item']}" if "item" in skin else f"{skin.get('bml')} model {skin.get('model', 0)}")
            fields.append(("Model", what + " (Caelum caelum_card_skin.txt)"))
        if card.get("sounds"):
            fields.append(("Sounds", f"{len(card['sounds'])} changed (Caelum caelum_card_sound.txt)"))
        fields.append(("Artwork", "the picture set in the wizard, shown above (Import → Card Art PNG… with this card selected "
                                  "changes it); without one the placeholder its number has on the disc"))
        fields.append(("Editing", "Edit → Card Stats… and Card Text… open at this card (its stats, names and text are kept in "
                                  "caelum_new_cards.json). New Card… lists this project's new cards on its Welcome page (remove one there or with Undo). "
                                  "The pack holds it in the grown card table, the TextCard files and caelum_card_alias.txt."))
        self.related_list.insert("end", f"Base card: #{card['base']:03d} {base[0]}");self.related_targets.append(("card", card["base"]))
        from . import custom_cards
        if any(c["id"] == card["id"] for c in custom_cards.creature_cards(self.project)):
            fields.append(("Its model and sounds", f"Creatures > Custom Creatures and Audio > Custom Sounds (double-click them in Related)"))
            self.related_list.insert("end", f"Model:  {custom_cards.model_text(card)} (Custom Creatures)");self.related_targets.append(("custom_creature", card["id"]))
            self.related_list.insert("end", "Sounds:  Custom Sounds");self.related_targets.append(("custom_sounds", card["id"]))
        self.show_fields(fields)
        # the card table stays the selection so the card art actions (keyed by card id) work; Card Stats / Card Text
        # open at the card and edit its caelum_new_cards.json entry
        self.selected = self.card_definition_asset();self.selected_card_row = card_id;self.selected_new_card = True
        self.show_card_art(card_id)

    def show_card(self, card):
        from . import card_models
        names = card_models.card_names(self.report, self.project)
        name, kind = names.get(card, ("", "?"))
        self.related_list.delete(0, "end");self.related_targets = []
        fields = [("Card", card_models.title(names, card)), ("Type", kind)]
        catalog = self.card_model_catalog()
        for tab in ("Creatures", "Items"):
            row = self.card_model_row(tab, card) if catalog else None
            if row is None:continue
            model = self.report["assets"][row["model"]]["name"] if row.get("model") is not None else "(none)"
            label = "Creature model" if tab == "Creatures" else "Item model"
            fields.append((label, model + f" (open it in the {tab} tab: double-click it in Related)"))
            self.related_list.insert("end", f"{label}:  {model}");self.related_targets.append(("card_model", tab, card))
        if catalog is None:
            fields.append(("Model", "working out the card models…"))
        elif len(fields) == 2:
            fields.append(("Model", "none: story characters use player models (NPCs tab); action and assist cards have no model"))
        from . import card_art
        if 1 <= card <= card_art.MAX_CARD:
            big = card_art.members(card, card_art.BIG)
            fields.append(("Artwork", f"{card_art.ARCHIVE}: big art #{big[0]}-#{big[-1]} (four 256×256 tiles, 2×2; not every card has one), "
                                      f"full art #{card_art.member_index(card)} (256×256), thumbnail #{card_art.member_index(card, card_art.THUMB)} "
                                      "(64×64). The largest is shown above; Import / Export → Card Art PNG… cover every version"))
        fields.append(("Editing", "Edit → Card Stats… opens this card's cost, HP, AP, TP, movement and abilities; "
                                  "Edit → Card Text… its name and description"))
        if not self.related_targets:
            self.related_list.insert("end", "(no model for this card)");self.related_targets.append(None)
        self.show_fields(fields)
        self.selected = self.card_definition_asset();self.selected_card_row = card;self.selected_new_card = False
        self.show_card_art(card)

    def go_to_card(self, card):
        self.tabs.select(CATEGORIES.index("Cards"));self.root.update()
        if self.search.get():
            self.search.set("")
        self.refresh()
        if self.tree.exists(f"crd{card}"):
            self.tree.selection_set(f"crd{card}");self.tree.see(f"crd{card}");self.selection()
            self.status.set(f"Showing card {card}")

    def go_to_card_model(self, tab, card):
        self.tabs.select(CATEGORIES.index(tab));self.root.update()
        if self.search.get():
            self.search.set("")
        self.refresh()
        iid = ("crm" if tab == "Creatures" else "itm") + str(card)
        if self.tree.exists(iid):
            self.tree.selection_set(iid);self.tree.see(iid);self.selection()
            self.status.set(f"Showing the model of card {card}")

    def card_model_tab(self, card):
        """'Creatures' / 'Items' when the card has a model (catalog ready), else None."""
        for tab in ("Creatures", "Items"):
            if self.card_model_row(tab, card) is not None:
                return tab
        return None

    def list_town_motions(self, query, at="end"):
        from . import motion_catalog as mc
        town = self.town_motions()
        if town is None:
            return
        rows = [m for m in town["motions"] if query in mc.town_title(m).lower() + " town npc"]
        if not rows:
            return
        self.tree.insert("", at, iid="grptwn", text=f"Town NPC motions in PlyMotionNpcTown.cpt ({len(rows)})", open=bool(query),
                         values=("one REL, four motions", "", ""))
        for m in rows:
            self.tree.insert("grptwn", "end", iid=f"twn{m['index']}", text=mc.town_title(m),
                             values=(f"Town NPC motion · {m['frames']} frames, {m['bones']} bones", "",
                                     "Modified" if self.asset_modified(town["library"]) else "Edit via an NPC's glTF"))

    def show_town_motion(self, index):
        from . import motion_catalog as mc
        town = self.town_motions();m = town["motions"][index]
        users = [(i, n) for i, n in enumerate((self.characters or {}).get("field_npcs", [])) if mc.town_group(n.get("cls"))]
        self.write_details("\n".join([mc.town_title(m), "",
            f"Motion {index} of PlyMotionNpcTown.cpt (an encrypted REL of four motions, NpcTownMotion_Load): {m['frames']} frames "
            f"over {m['bones']} bones, {m['keyed']} of them keyed.", "",
            "Every town NPC class plays these four (the male, female, soldier, scientist, aide, governor, secretary and "
            "NPC xxW00 classes; each group with its own speeds). Export an NPC with animations to edit them.",
            "" if self.characters is not None else "Open the NPCs tab once to list the NPC classes that use it."]))
        self.related_list.delete(0, "end");self.related_targets = []
        self.related_list.insert("end", f"Motion file:  {self.report['assets'][town['container']]['name']}");self.related_targets.append(town["container"])
        for i, n in users:
            self.related_list.insert("end", f"NPC:  {n['name']} ({n['cls']})");self.related_targets.append(("field_npc", i))

    def go_to_field_npc(self, index):
        self.tabs.select(CATEGORIES.index("NPCs"));self.root.update()
        if self.search.get():
            self.search.set("")
        self.refresh()
        if self.tree.exists(f"fld{index}"):
            self.tree.selection_set(f"fld{index}");self.tree.see(f"fld{index}");self.selection()

    def console_window(self):
        """File > Console Log… (console_log.ConsoleWindow): the Modkit's log; verbose while the window is open."""
        existing = getattr(self, "console", None)
        if existing is not None and existing.window.winfo_exists():
            existing.window.lift()
            return existing
        from .console_log import ConsoleWindow
        self.console = ConsoleWindow(self.root)
        return self.console

    def about_window(self):
        """File > About the Modkit (about_window): logo, description, version, creator, View on GitHub."""
        existing = getattr(self, "about", None)
        if existing is not None and existing.window.winfo_exists():
            existing.window.lift()
            return existing
        from .about_window import AboutWindow
        self.about = AboutWindow(self.root)
        return self.about

    def mcp_server(self):
        """The Modkit's MCP server (made on first use; not started here)."""
        if self.mcp is None:
            from . import mcp_server, mcp_tools
            self.mcp = mcp_server.Server(mcp_tools.GuiHost(self))
        return self.mcp

    def start_mcp(self):
        """Start the MCP server when its settings say so (launch, and after a language switch)."""
        from . import mcp_server
        try:
            if not mcp_server.load_settings()["enabled"]:
                return False
            server = self.mcp_server()
            if not server.start():
                self.status.set(f"MCP server: {server.error}")
                return False
            return True
        except Exception as error:
            self.status.set(f"MCP server could not start: {error}")
            return False

    def stop_mcp(self):
        if self.mcp is not None:
            try:
                self.mcp.stop()
                self.mcp.dispatcher.host.close()
            except Exception:
                pass
            self.mcp = None

    def mcp_settings_window(self):
        """File > MCP Settings… (mcp_window): the MCP server's switch, port, token and permissions, and Help with the
        setup of an AI agent. One window at a time."""
        existing = self.mcp_window
        if existing is not None and existing.window.winfo_exists():
            existing.window.lift()
            return existing
        from .mcp_window import McpWindow
        self.mcp_window = McpWindow(self.root, self.mcp_server())
        return self.mcp_window

    def savefile_tools_window(self, folder=None):
        """File > Savefile Tools (savefile_window): the characters in Caelum's saves, exported as glTF. Needs a loaded
        disc (it supplies the models), not a project; one window at a time."""
        if self.report is None or self.scanning:
            return None
        existing = getattr(self, "savefile_tools", None)
        if existing is not None and existing.window.winfo_exists():
            existing.window.lift()
            return existing
        from .savefile_window import SavefileTools
        self.savefile_tools = SavefileTools(self, folder)
        return self.savefile_tools

    def motion_library(self):
        """The player motion library (motion_catalog) of the open disc, built once per catalog; None when unavailable."""
        if getattr(self, "motions_for", None) is not self.report:
            from . import motion_catalog
            self.motions_for, self.motions_error = self.report, None
            try:
                self.motions = motion_catalog.build(self.report)
            except Exception as error:
                self.motions, self.motions_error = None, str(error)
        return self.motions

    def town_motions(self):
        """The town NPC motion library (motion_catalog.town_library), built once per catalog; None when unavailable."""
        if getattr(self, "town_for", None) is not self.report:
            from . import motion_catalog
            self.town_for = self.report
            try:
                self.town = motion_catalog.town_library(self.report)
            except Exception:
                self.town = None
        return self.town

    def town_plays(self, npc):
        from . import motion_catalog
        return motion_catalog.town_group(npc.get("cls")) is not None

    def list_motions(self, query, at="end"):
        """Files tab (top): the motions of PlyMotionData.rlc, one row each (iid mot<chunk>), in a closed group."""
        from . import motion_catalog as mc
        library = self.motion_library()
        if library is None:
            return
        rows = [m for m in library["motions"] if query in (mc.title(m) + " " + mc.use_text(m["uses"])).lower()]
        if not rows:
            return
        self.tree.insert("", at, iid="grpmot", text=f"Player motions in PlyMotionData.rlc ({len(rows)})", open=bool(query),
                         values=("one motion per chunk", "", ""))
        for m in rows:
            self.tree.insert("grpmot", "end", iid=f"mot{m['chunk']}", text=mc.title(m),
                             values=(f"{'Player motion' if m['uses'] else 'Unused motion'} · {m.get('frames', '?')} frames, {m.get('bones', '?')} bones",
                                     f"{m['size']:,}", "Modified" if self.asset_modified(library["library"]) else
                                     ("Edit via a character's glTF" if m["uses"] else "Export via a character's glTF")))
        self.count.set(self.count.get() + f" · {len(rows):,} player motions")

    def motion_users(self, chunk):
        """Named appearances (index, entry) whose class plays motion `chunk`."""
        from . import motion_catalog as mc
        library = self.motion_library()
        if library is None or self.characters is None:
            return []
        m = library["motions"][chunk]
        groups = {row for s, row, _, _ in m["uses"] if s == "field"}
        everyone = any(s in ("lobby", "battle") for s, _, _, _ in m["uses"])
        return [(i, r) for i, r in enumerate(self.characters["records"])
                if everyone or mc.groups_for(r.get("class_index")) in groups]

    def show_motion(self, chunk):
        from . import motion_catalog as mc
        library = self.motion_library()
        m = library["motions"][chunk]
        users = self.motion_users(chunk)
        lines = [mc.title(m), "",
                 f"Chunk {chunk} of PlyMotionData.rlc: {m['size']:,} bytes encrypted, one motion of {m.get('frames', '?')} frames "
                 f"over {m.get('bones', '?')} bones ({', '.join(m.get('channels', [])) or m.get('error', '')}).",
                 "", "Where the game plays it: " + mc.use_text(m["uses"]) + ".",
                 "", "Lobby and battle motions are loaded for every player; field motions per class group (from the "
                 "character's class) and weapon kind."]
        if self.characters is None:
            lines += ["", "Open the NPCs tab once to list the named characters that use it."]
        else:
            lines += ["", f"Named characters using it: {len(users)}" + (" (every character: a lobby / battle motion)" if
                                                                        any(s in ('lobby', 'battle') for s, _, _, _ in m['uses']) else "")]
        self.write_details("\n".join(lines))
        self.related_list.delete(0, "end");self.related_targets = []
        self.related_list.insert("end", f"Motion library:  {self.report['assets'][library['library']]['name']}")
        self.related_targets.append(library["library"])
        for i, r in users:
            self.related_list.insert("end", f"Character:  {r['name'] or r['table'] + ' #' + str(r['index'])} (class {r.get('class_index')})")
            self.related_targets.append(("appearance", i))

    def related_motions(self, class_indices):
        """Related-list rows for the motions of characters of these classes."""
        from . import motion_catalog as mc
        library = self.motion_library()
        if library is None:
            if getattr(self, "motions_error", None):
                self.related_list.insert("end", f"(motions unavailable: {self.motions_error})");self.related_targets.append(None)
            return
        chunks = sorted({c for cls in class_indices for c in mc.character_motions(library, cls)})
        groups = sorted({mc.groups_for(c) for c in class_indices if mc.groups_for(c) is not None})
        self.related_list.insert("end", f"Motions ({len(chunks)}; field motions of class group {', '.join(map(str, groups))}, lobby and battle motions):")
        self.related_targets.append(None)
        for c in chunks:
            m = library["motions"][c]
            self.related_list.insert("end", f"  Animation:  {mc.title(m)}: {mc.use_text(m['uses'])[:90]}")
            self.related_targets.append(("motion", c))

    def go_to_motion(self, chunk):
        self.tabs.select(CATEGORIES.index("Files"));self.root.update()
        if self.search.get():
            self.search.set("")
        self.refresh()
        if self.tree.exists(f"mot{chunk}"):
            self.tree.selection_set(f"mot{chunk}");self.tree.see(f"mot{chunk}");self.selection()
            self.status.set(f"Opened motion {chunk} of PlyMotionData.rlc (Files)")

    def go_to_appearance(self, index, prefix="npc"):
        self.tabs.select(CATEGORIES.index("NPCs"));self.root.update()
        if self.search.get():
            self.search.set("")
        self.refresh()
        if self.tree.exists(f"{prefix}{index}"):
            self.tree.selection_set(f"{prefix}{index}");self.tree.see(f"{prefix}{index}");self.selection()

    def schedule_auto_preview(self, action):
        """Start `action` (a preview) once the selection has stayed on the same row for AUTO_PREVIEW_DELAY ms."""
        if getattr(self, "auto_preview_after", None):
            self.root.after_cancel(self.auto_preview_after)
        chosen = self.tree.selection()
        def run():
            self.auto_preview_after = None
            if self.tree.selection() != chosen:
                return
            # only while the 3D view is on screen (a hidden or minimised window starts no native viewport): wait for it
            if not self.orbit.winfo_viewable():
                self.auto_preview_after = self.root.after(AUTO_PREVIEW_DELAY, run)
            else:
                self.auto_preview_quiet = self.preview_generation + 1   # its failure is shown in the 3D area, not a dialog
                action()
        self.auto_preview_after = self.root.after(AUTO_PREVIEW_DELAY, run)
        self.orbit.load({"placeholder": "Loading the preview…"})

    def auto_preview_asset(self, asset):
        """The selected asset's preview, when this tab shows the 3D view and Preview 3D applies to it."""
        if self.category() not in MODEL_TABS or asset["kind"] not in PREVIEW_KINDS:
            return
        action = next((a for a in self.actions if a["name"] == "Preview 3D"), None)
        if action is not None and self.category() in action.get("tabs", ()):
            self.schedule_auto_preview(self.preview)

    def list_imported_files(self):
        if not self.project or not self.report or not self.tree.winfo_exists():return
        from . import modpack_import
        category = self.category();query = self.search.get().lower()
        rows = modpack_import.load(self.project)['entries']
        self.imported_rows = {f"impfile{n}": (k, row) for n, (k, row) in enumerate(sorted(rows.items()))
                              if (category == "Files" or category == row['category'] or category in row.get('tabs', [])) and query in row['name'].lower()}
        if not self.imported_rows:return
        if self.tree.exists('grpimported'):self.tree.delete('grpimported')
        self.tree.insert('', 'end', iid='grpimported', text='Imported modpack files', open=True,
                         values=('finished files kept for the next build', '', 'Export'))
        for iid, (_, row) in self.imported_rows.items():
            self.tree.insert('grpimported', 'end', iid=iid, text=row['name'], values=('Imported file', '', 'Export'))

    def selection(self, _=None):
        selection = self.tree.selection()
        if not selection:
            return
        iid = selection[0]   # a Custom Creatures / Custom Sounds row, for custom_row (cheap: no Tk call per button check)
        self.custom_selection = (("creature", int(iid[3:])) if iid.startswith("ccr") and iid[3:].isdigit() else
                                 ("sound",) + tuple(int(x) for x in iid[3:].split("_")) if iid.startswith("csd") else None)
        self.hide_bml_bar()   # a BML preview shows it again
        self.preview_generation += 1
        if self.preview_future:
            self.preview_future.cancel()
        self.selected_music = None
        self.imported_selection = None
        if selection[0] in getattr(self, "imported_rows", {}):
            from . import modpack_import
            self.imported_selection, row = self.imported_rows[selection[0]]
            self.selected = modpack_import.asset(self.project)['id']
            self.selected_new_card = False;self.selected_card_row = None;self.selected_npc = None
            self.orbit.load({})
            self.show_fields([("File", row['name']), ("Import", "This finished game file is kept in the project and included in the next modpack build. Later edits to the same game file replace it."),
                              ("Export", "Export Raw File saves the imported file.")])
            self.update_controls();return
        if selection[0].startswith(("grpaud", "msc", "slt", "anc", "csd")):
            self.select_audio_row(selection[0])
            return
        if selection[0].startswith("twn"):
            self.selected = None;self.selected_npc = None
            self.orbit.load({})
            self.show_town_motion(int(selection[0][3:]))
            self.update_controls()
            return
        if selection[0].startswith(("pgr", "pga")):
            self.show_parameter_group(selection[0])
            return
        if selection[0].startswith(("qgr", "qch")):
            self.show_quest_group(selection[0])
            return
        if selection[0].startswith(("cgr", "cgu")):
            self.show_character_group(selection[0])
            return
        if selection[0].startswith(("sgr", "sgl", "sgs", "sgc", "sgf")):
            self.show_scene_group(selection[0])
            return
        if selection[0].startswith("prg"):
            self.selected_npc = None;self.selected = None
            self.orbit.load({})
            self.update_controls()
            return
        if selection[0].startswith("prp"):
            self.selected_npc = None
            self.orbit.load({})
            self.show_prop(int(selection[0][3:]))
            return
        self.preview_override = None
        if selection[0] == "grpccr":   # Custom Creatures group
            self.selected_npc = None;self.selected = None;self.selected_card = None
            self.orbit.load({});self.related_list.delete(0, "end");self.related_targets = []
            self.write_details(CUSTOM_CREATURES_HELP);self.update_controls()
            return
        if selection[0].startswith("ccr"):   # a new creature card of the project (custom_cards)
            self.selected_npc = None;self.selected = None;self.selected_card = None
            self.orbit.load({})
            self.show_custom_creature(int(selection[0][3:]))
            return
        if selection[0].startswith(("e2c", "e2i")):   # Episode I&II creature / item models (ep12_models)
            self.selected_npc = None;self.selected = None
            self.orbit.load({})
            self.show_ep12_model("Creatures" if selection[0].startswith("e2c") else "Items", int(selection[0][3:]))
            return
        if selection[0].startswith(("e2g", "e2k")):
            self.selected_npc = None;self.selected = None
            self.orbit.load({})
            self.update_controls()
            return
        if selection[0].startswith(("crm", "itm")):
            self.selected_npc = None;self.selected = None
            self.orbit.load({})
            self.show_card_model("Creatures" if selection[0].startswith("crm") else "Items", int(selection[0][3:]))
            return
        if selection[0].startswith("crd"):
            self.selected_npc = None;self.selected = None
            self.orbit.load({})
            self.show_card(int(selection[0][3:]))
            self.update_controls()
            return
        if selection[0].startswith("crn"):   # a new card of the project (Custom cards)
            self.selected_npc = None;self.selected = None
            self.orbit.load({})
            self.show_new_card(int(selection[0][3:]))
            self.update_controls()
            return
        if selection[0].startswith(("bmp", "bgr")):   # Battles subcategories
            self.selected_npc = None;self.selected = None
            self.orbit.load({})
            self.write_details(self.battle_group_text(selection[0]))
            self.show_related(None)
            self.update_controls()
            return
        if selection[0] == "grpcustom" or selection[0].startswith(("grpqch", "grpqdq")) or selection[0] == "grpqnew":
            self.selected_npc = None;self.selected = None
            self.orbit.load({})
            self.write_details(self.custom_group_text(selection[0]))
            self.show_related(None)
            self.update_controls()
            return
        self.selected_card_row = None
        if selection[0].startswith("mot"):
            self.selected = None;self.selected_npc = None
            self.orbit.load({})
            self.show_motion(int(selection[0][3:]))
            self.update_controls()
            return
        if selection[0].startswith(("npc", "fld", "grp", "scn", "nqa")):
            self.selected = None
            self.selected_npc = None if selection[0].startswith("grp") else (selection[0][:3], int(selection[0][3:]))
            self.orbit.load({})
            self.hide_anim_bar()   # (preview_character shows it again for a character with motions)
            entry = self.npc_record(*self.selected_npc) if self.selected_npc else None
            if self.selected_npc and entry is None:   # a new Story Character card no longer in the project (Undo)
                self.selected_npc = None
                self.write_details("This card is no longer in the project.")
            if self.selected_npc:
                kind, index = self.selected_npc
                text = character_details(entry) if kind != "fld" else field_npc_details(entry)
                if kind == "nqa":
                    text = self.quest_look_text(index) + "\n\n" + text
                if kind == "scn":
                    text = (f"NEW STORY CHARACTER: card {index}, {entry['name']}, made with New Card…. Its body is "
                            f"{entry['body_of']}'s (the record below): Caelum draws that look in battles unless the card "
                            "has a custom model.\nImport glTF gives the card its own model, built on this body (export "
                            "this character, edit the file in Blender, import it); Restore Asset removes the model again. "
                            "No other character changes.\n\n" + text)
                if kind == "fld" and self.characters.get("ep12"):   # no slot pool or placement tables yet
                    self.related_list.delete(0, "end");self.related_targets = []
                    text = self.related_ep12_field_npc(entry) + text
                elif kind == "fld":
                    slot = self.npc_slot_text(index)
                    if slot:
                        text = slot + "\n\n" + text
                    text += "\n\n" + self.npc_placement_text(index)
                    self.show_npc_related(index)
                else:
                    self.related_list.delete(0, "end");self.related_targets = []
                    if kind == "npc":
                        self.related_npc_quests(entry)
                    if kind == "nqa":
                        self.related_quest_look(index)
                    self.related_motions([entry.get("class_index")])
                from . import story_chars
                custom = story_chars.model_of(self.project, entry) if kind != "fld" else None
                if custom:
                    text = ((f"CUSTOM MODEL: {custom['bml']} (from the disc; {custom['triangles']:,} triangles, {custom['textures']} texture(s)).\n"
                             if custom.get("disc") else
                             f"CUSTOM MODEL: {custom['bml']} (in the modpack; {custom['triangles']:,} triangles, {custom['textures']} texture(s)).\n") +
                            "Caelum draws it for this character's card in battles, in place of the parts below. "
                            "Export glTF writes this model; Import glTF replaces it; Restore Asset removes it.\n\n" + text)
                # Story Characters: Import glTF makes a single custom model and never writes the shared part files
                # (story_chars), so the sharing list is not shown for them. The data stays (add_sharing) for other tools.
                warnings = [] if kind == "nqa" or (kind != "fld" and story_chars.is_story_character(entry)) else \
                    character_catalog.sharing_warnings(self.characters, kind, entry)
                if warnings:
                    # Shown first: edits to this character change these too (see character_catalog.add_sharing).
                    text = "⚠ SHARED: editing this character also changes the following.\n" + \
                           "\n".join("  • " + w for w in warnings) + "\n\n" + text
                self.write_details(text)
                if self.category() in MODEL_TABS:
                    self.schedule_auto_preview(self.preview_character)
            self.update_controls()
            return
        self.selected_npc = None
        if selection[0].startswith("cap"):
            self.selected = None
            cap = capabilities(game_profiles.game(self.report))[int(selection[0][3:])]
            self.show_fields([("Name", cap["format"]), ("What it is", "Reading: " + cap["read"]),
                              ("Working with it", "Writing: " + cap["write"]), ("Warnings", "Limits: " + cap["gate"])])
            return
        self.selected = int(selection[0])
        self.update_controls()
        asset = self.report["assets"][self.selected]
        issues = [x["message"] for x in self.report["issues"] if x["asset"] == self.selected]
        self.show_related(asset)
        self.show_fields(self.asset_fields(asset, issues))
        self.orbit.load({})
        self.update_texture_view(asset)
        self.show_loop()
        self.auto_preview_asset(asset)

    def list_characters(self, query):
        """The NPC tab: named stock appearances, their recipes built once per disc in the worker."""
        if not game_profiles.has_tables(self.report, "character_tables"):
            self.list_ep12_npcs(query)   # Episode I&II: NPC model files; recipes need the build's own tables
            return
        if self.characters is None:
            self.count.set("")
            self.write_details("Building character recipes with the game's own loader routines (first time per disc; "
                               "cached afterwards)…")
            if self.characters_building is not self.report:
                report = self.characters_building = self.report
                self.status.set("Building character recipes…")
                def work():
                    try:
                        self.events.put(("characters", self.generation, (report, character_catalog.build(report))))
                    except Exception as error:
                        self.events.put(("characters_error", self.generation, (report, str(error))))
                self.preview_pool.submit(work)
            return
        if self.characters.get("ep12"):   # Episode I&II: its recipes and its NPC model files (no Episode III classes)
            self.list_ep12_npcs(query)
            return
        rows = [(i, r) for i, r in enumerate(self.characters["records"])
                if query in (r["name"] + " " + r["table"] + " " + " ".join(p["requested_name"] for p in r["parts"].values())).lower()]
        fields = [(i, n) for i, n in enumerate(self.characters.get("field_npcs", []))
                  if query in (n["name"] + " " + n["cls"] + " " + n["model_name"] + " " + (n["container"] or "")).lower()]
        unused = [(i, n) for i, n in fields if n.get("unused")]
        fields = [(i, n) for i, n in fields if not n.get("unused")]
        from . import npc_pool
        named = npc_pool.names(self.project, self.characters)   # this project's new NPCs, by slot type
        slot_of = {s["entry"]: s for s in npc_pool.slots(self.characters)}
        new = [(i, n, named[slot_of[i]["type"]]) for i, n in fields if i in slot_of and slot_of[i]["type"] in named]
        fields = [(i, n) for i, n in fields if not (i in slot_of and slot_of[i]["type"] in named)]
        self.count.set(f"{len(rows):,} appearances · {len(fields):,} field NPC classes · {len(unused):,} unused NPCs")
        from . import story_chars
        try:
            stories = [story_chars.new_entry(self.project, self.characters, c["id"]) for c in story_chars.new_story_cards(self.project)] \
                if self.project else []
            models = story_chars.load(self.project)
        except Exception:
            stories, models = [], {}
        stories = [e for e in stories if e is not None and query in (e["name"] + " " + e["body_of"] + " story character").lower()]
        if stories:   # this project's new Story Character cards (New Card…): their model is edited here
            self.tree.insert("", "end", iid="grpscn", text=f"New Story Characters ({len(stories)})", open=True,
                             values=("this project's new Story Character cards (New Card…)", "", ""))
            for e in stories:
                card = e["new_card"];row = models.get(card)
                look = (f"custom model {row['bml']}" if row else f"looks like {e['body_of']}")
                self.tree.insert("grpscn", "end", iid=f"scn{card}", text=e["name"],
                                 values=(f"card {card} · {look}", "1 model" if row else f"{len(e['parts'])} parts",
                                         "Modified" if row else self.npc_can_do("scn", e)))
        if new:   # this project's NPCs (New NPC…) first, like the other tabs' custom subcategories
            self.tree.insert("", "end", iid="grpnew", text=f"Custom NPCs ({len(new)})", open=True,
                             values=("added by this project (New NPC…), in free slots", "", ""))
            for i, n, record in new:
                self.tree.insert("grpnew", "end", iid=f"fld{i}", text=record["name"],
                                 values=(f"slot {n['name']} · {n['container'] or n['model_name']}", "1 model", self.npc_can_do("fld", n)))
        self.tree.insert("", "end", iid="grpapp", text=f"Named appearances ({len(rows)})", open=True,
                         values=("assembled from parts", "", ""))
        for i, r in rows:
            self.tree.insert("grpapp", "end", iid=f"npc{i}", text=r["name"] or f"({r['table']} #{r['index']})",
                             values=(f"{r['table']} #{r['index']}", f"{len(r['parts'])} parts", self.npc_can_do("npc", r)))
        self.tree.insert("", "end", iid="grpfld", text=f"Field NPC classes ({len(fields)})", open=True,
                         values=("single model", "", ""))
        for i, n in fields:
            self.tree.insert("grpfld", "end", iid=f"fld{i}", text=n["name"] + (" · free slot" if i in slot_of else ""),
                             values=(f"{n['cls']} · {n['container'] or n['model_name']}", "1 model", self.npc_can_do("fld", n)))
        self.tree.insert("", "end", iid="grpunu", text=f"Unused NPCs ({len(unused)})", open=True,
                         values=("never loaded by the game", "", ""))
        for i, n in unused:
            self.tree.insert("grpunu", "end", iid=f"fld{i}", text=n["name"],
                             values=(f"not loaded by the game · {n['container'] or n['model_name']}", "1 model", self.npc_can_do("fld", n)))
        self.write_details("Named appearances: records from npcplayerchar.dat and gameshowchar.dat, with the parts, textures "
                           "and proportion morphs the game's loader picks for each.\nField NPC classes: the game's NPC "
                           "objects that draw one model (from a BML or a model REL) with its own textures; \"free slot\" marks the 21 classes no quest on the disc places, which New NPC… can turn into new NPCs.\nNew NPCs: this project's NPCs made with New NPC….\nUnused NPCs: NPC models on the disc that no code or data of this game loads (Episode I/II leftovers); edits to them have no effect in game.\nNot covered: "
                           "quest-specific appearance overrides. Related lists the quest scripts that create a selected named "
                           "appearance.")

    def list_ep12_npcs(self, query):
        """NPCs tab on an Episode I&II disc: the named appearances (npcplayerchar.dat / gameshowchar.dat recipes, built
        by character_catalog.build with the build's own tables, phase 7) and every NPC model file
        (character_catalog.ep12_field_npcs), with Preview, Export / Import Character glTF (with the NPC model replacement) as on
        Episode III. A build whose tables were not found shows the model files only."""
        if self.characters is None or not self.characters.get("ep12"):
            self.characters = {"records": [], "field_npcs": character_catalog.ep12_field_npcs(self.report), "ep12": True}
        rows = [(i, r) for i, r in enumerate(self.characters["records"])
                if query in (r["name"] + " " + r["table"] + " " + " ".join(p["requested_name"] for p in r["parts"].values())).lower()]
        fields = [(i, n) for i, n in enumerate(self.characters["field_npcs"])
                  if query in (n["name"] + " " + n["model_name"] + " " + (n["texture_name"] or "")).lower()]
        self.count.set((f"{len(rows):,} appearances · " if self.characters["records"] else "") + f"{len(fields):,} NPC models")
        if self.characters["records"]:
            self.tree.insert("", "end", iid="grpapp", text=f"Named appearances ({len(rows)})", open=True,
                             values=("assembled from parts", "", ""))
            for i, r in rows:
                self.tree.insert("grpapp", "end", iid=f"npc{i}", text=r["name"] or f"({r['table']} #{r['index']})",
                                 values=(f"{r['table']} #{r['index']}", f"{len(r['parts'])} parts", self.npc_can_do("npc", r)))
            records = self.characters["records"]
            drawn_names = lambda l: ", ".join(records[r]["name"] for r in l["drawn_for"] if 0 <= r < len(records))
            # found by its own name, its quest and the NPCs it stands in for (search HOPKINS: MARVEL in Seat of the Heart)
            looks = [(k, l) for k, l in enumerate(self.npc_quest_looks()) if l.get("entry")
                     and query in (l["name"] + " " + l["title"] + " " + drawn_names(l) + " quest appearance").lower()]
            if looks:
                self.tree.insert("", "end", iid="grpnqa", text=f"Quest appearances ({len(looks)})", open=True,
                                 values=("a quest's own look, read only", "", ""))
                for k, l in looks:
                    drawn = drawn_names(l)
                    self.tree.insert("grpnqa", "end", iid=f"nqa{k}", text=l["name"],
                                     values=(l["title"] + (f" · in {drawn}'s place" if drawn else ""),
                                             f"{len(l['entry']['parts'])} parts", "Export, View"))
        self.tree.insert("", "end", iid="grpfld", text=f"NPC models ({len(fields)})", open=True,
                         values=("one model with its own textures", "", ""))
        for i, n in fields:
            self.tree.insert("grpfld", "end", iid=f"fld{i}", text=n["name"],
                             values=(n["texture_name"] or "no texture bank of its own", "1 model", self.npc_can_do("fld", n)))
        self.write_details(("Named appearances (Episode I&II disc): records from npcplayerchar.dat and gameshowchar.dat, "
                            "with the parts, textures and proportion morphs the game's loader picks for each (this build's "
                            "own game tables); Related lists the quests that create one.\n"
                            "Quest appearances: looks a quest carries itself; the game draws the NPC the quest creates "
                            "next with one instead of its own record (Soul of Steel's TACHIBANA). Read only.\n"
                            if self.characters["records"] else "") +
                           "NPC models (Episode I&II disc): every NPC model on the disc, with its own textures: the models "
                           "of the NPC archives (bm_n_*, bm_nc*, bm_npc_*, rico_*) and the model RELs (npc_*_data.rel) "
                           "with their texture banks. Preview, export, import and replace them as on Episode III.\n"
                           "Not yet for Episode I&II: which game class loads each NPC model, where quests place them, "
                           "and the NPC models' animations.")

    def export_character(self):
        """Skinned rest-pose .glb of the selected NPC (character_gltf), written in the worker."""
        if self.selected_npc is None or self.characters is None:
            return
        kind, index = self.selected_npc
        entry = self.npc_record(kind, index)
        if entry is None:
            return
        stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in entry["name"]) or "character"
        from . import gltf_dialog, story_chars
        # A Story Character with a custom model (a new card's own model too): the export is that model, the one the
        # preview shows and Caelum draws; edited, it imports back as the character's model (story_chars.export_model).
        custom = story_chars.model_of(self.project, entry) if kind != "fld" and self.project else None
        folder = Path(getattr(self, "gltf_folder", None) or Path.home())
        answer = gltf_dialog.ask(self.root, "Export character as skinned glTF", "save", str(folder / (stem + ".glb")),
                                 include=getattr(self, "include_animations", True))
        if not answer:
            return
        path, self.include_animations = answer
        self.gltf_folder = str(Path(path).parent)
        report, project = self.report, self.project
        library = self.motion_library() if kind != "fld" and self.include_animations else None
        town = self.town_motions() if kind == "fld" and self.include_animations and self.town_plays(entry) else None
        from . import motion_catalog as _mc
        own_bml = kind == "fld" and self.include_animations and entry.get("cls") in _mc.OWN_BML
        self.status.set(f"Exporting {entry['name']}" + (" with its motions (about 15 s)…" if library else " with the town NPC motions…" if town else "…"))
        def work():
            try:
                if custom:
                    motions = None
                    if library is not None:
                        from . import motion_catalog, character_motion
                        motions = motion_catalog.export_motions(report, library, entry.get("class_index"), character_motion.decode)
                    glb, info = story_chars.export_model(report, project, custom, entry["name"], motions=motions)
                    Path(path).write_bytes(glb)
                    self.events.put(("character_gltf", self.generation, (path, info)))
                    return
                # The character as the project has it (its edited parts, shapes and textures); the file records
                # which edits, and its import compares against that state (character_import.plan).
                edits = (character_assembly.npc_project_overrides(report, project, entry) if kind == "fld"
                         else character_assembly.project_overrides(report, project, entry))
                with character_assembly.baseline(edits):
                    if kind == "fld":
                        assembly = character_catalog.npc_assembly(report, entry)
                        motions = None
                        if town is not None:   # the town NPC motions its class plays (motion_catalog)
                            from . import motion_catalog, character_motion
                            motions = motion_catalog.export_town_motions(report, town, character_motion.decode)
                        elif own_bml:          # the walking mekas: the motions in their own BML
                            from . import motion_catalog, character_motion
                            motions = motion_catalog.export_own_motions(report, entry, character_motion.decode_nmdm)
                        elif self.include_animations and entry.get("model_asset") is not None:
                            # the motions of BML files the 3D preview plays on its model (model_motions)
                            from . import model_motions
                            members = model_motions.merged_members(report, report["assets"][entry["model_asset"]])
                            motions = model_motions.export_entries(report, project, members) or None
                        glb, info = character_gltf.export(assembly, report, motions=motions)
                    else:
                        # Named characters: native shape 0 as the mesh, proportion shapes 1-6 as shape keys valued
                        # with this character's weights (character_shapes), so edits to the morph come back.
                        assembly = character_assembly.assemble(report, entry)
                        shapes, weights = character_gltf.shape_keys(report, entry)
                        # The motions the character plays (motion_catalog): animations after a "Rest pose" one.
                        from . import motion_catalog, character_motion
                        motions = None
                        if library is not None:
                            motions = motion_catalog.export_motions(report, library, entry.get("class_index"), character_motion.decode)
                        glb, info = character_gltf.export(assembly, report, shapes=shapes, shape_weights=weights, motions=motions)
                        info["shape_keys"] = {character_gltf.SHAPE_KEY.format(s): round(w, 3) for s, w in enumerate(weights) if s and w}
                if edits:
                    info["project_edits"] = len(edits)
                Path(path).write_bytes(glb)
                self.events.put(("character_gltf", self.generation, (path, info)))
            except Exception as error:
                self.events.put(("gltf_error", self.generation, str(error)))
        self.preview_pool.submit(work)

    def npc_placements(self):
        """{field NPC index: [(set asset, record, where, position)]} for the open catalog/project (npc_links), cached."""
        key = (id(self.report), id(self.project), tuple(sorted((self.project.edits if self.project else {}).items())))
        if getattr(self, "npc_placements_key", None) != key:
            from . import npc_links, scene_import
            self.npc_placements_key = key
            self.npc_placements_cache = npc_links.placements(self.report, scene_import.Reader(self.report, self.project),
                                                             self.characters["field_npcs"])
        return self.npc_placements_cache

    def npc_quest_data(self):
        """(uses, looks) of npc_quests.scan for the open catalog/project, or None while the worker reads the quest
        scripts (every script is decoded: a few seconds, so never on the UI thread). Looks (Episode I&II only) carry
        their assembly-ready record (character_catalog.custom_records, as a save file's character) under "entry".
        Read again only when the disc or the project's quest scripts change; the "npc_quests" event refreshes the tab."""
        from . import quest_script
        assets = self.report["assets"]
        edits = self.project.edits if self.project else {}
        scripts = tuple(sorted((k, v) for k, v in edits.items() if k.isdigit() and int(k) < len(assets)
                               and quest_script.is_script(assets[int(k)])))
        key = (id(self.report), id(self.project), scripts)
        if getattr(self, "npc_quests_key", None) == key:
            return self.npc_quests_cache
        if getattr(self, "npc_quests_building", None) != key:
            self.npc_quests_building = key
            report, project, ep12 = self.report, self.project, game_profiles.is_ep12(self.report)
            def work():
                from . import npc_quests, scene_import
                try:
                    uses, looks = npc_quests.scan(report, scene_import.Reader(report, project))
                except Exception:
                    uses, looks = ({}, {}), []
                if not ep12:
                    looks = []
                try:
                    items = [{"table": report["assets"][l["pick"]]["name"].rsplit("/", 1)[-1], "index": l["label"],
                              "name": l["name"], "visual": character_catalog.native_visual(l["visual"])} for l in looks]
                    for look, entry in zip(looks, character_catalog.custom_records(report, items)):
                        look["entry"] = entry
                except Exception:
                    looks = []
                self.events.put(("npc_quests", self.generation, (key, (uses, looks))))
            self.preview_pool.submit(work)
        return None

    def npc_quest_uses(self):
        """({npcplayerchar.dat record: [quest script asset id]}, {asset id: quest name}), or None while being read."""
        data = self.npc_quest_data()
        return data[0] if data else None

    def related_npc_quests(self, entry):
        """Related rows: the quest scripts whose NPC-creating opcodes load this npcplayerchar.dat record, then the quest
        looks (npc_quest_looks) the game draws it with in some of them."""
        if entry.get("table", "").lower() != "npcplayerchar.dat":
            return
        from . import npc_quests
        if game_profiles.is_ep12(self.report):   # the field NPC model the same person is drawn with
            fields = (self.characters or {}).get("field_npcs") or []
            for model, where in npc_quests.field_npcs_for(entry.get("name", "")):
                k = next((k for k, n in enumerate(fields) if n["name"].lower() == model), None)
                if k is not None:
                    self.related_list.insert("end", f"NPC model:  {model} (as {where})")
                    self.related_targets.append(("field_npc", k))
        uses = self.npc_quest_uses()
        if uses is None:
            self.related_list.insert("end", "(finding the quests that create it…)");self.related_targets.append(None)
            return
        by_record, titles = uses
        rows = npc_quests.related_rows(self.report, by_record.get(entry["index"], []), titles)
        for label, asset_id in rows:
            self.related_list.insert("end", f"Quest:  {label}");self.related_targets.append(asset_id)
        if not rows:
            self.related_list.insert("end", "(no quest script creates this appearance)");self.related_targets.append(None)
        for k, look in enumerate(self.npc_quest_looks()):
            if entry["index"] in look["drawn_for"]:
                self.related_list.insert("end", f"Replaced by:  {look['name']} in {look['title']} (a look the quest draws in this NPC's place)")
                self.related_targets.append(("quest_look", k))

    def related_ep12_field_npc(self, entry):
        """Episode I&II NPC model standing for a named appearance (npc_quests.FIELD_NPCS): a Related row to that
        appearance and a details line (else '')."""
        from . import npc_quests
        found = npc_quests.field_npc_of(entry["name"])
        if not found:
            return ""
        who, where = found
        records = (self.characters or {}).get("records") or []
        k = next((k for k, r in enumerate(records) if r["table"].lower() == "npcplayerchar.dat"
                  and r["name"].strip().upper() == who), None)
        if k is not None:
            self.related_list.insert("end", f"Named appearance:  {records[k]['name']} (npcplayerchar.dat #{records[k]['index']})")
            self.related_targets.append(("appearance", k))
        return f"WHO: {who}, as {where}. In other quests the same person is a named appearance (Related).\n\n"

    def npc_quest_looks(self):
        """The quests' own NPC looks on an Episode I&II disc (npc_quests.looks), each with its assembly-ready record
        (character_catalog.custom_records, as a save file's character) under "entry"; cached like npc_quest_uses.
        Episode III discs: none (left as they were)."""
        if not game_profiles.is_ep12(self.report):
            return []
        data = self.npc_quest_data()
        return data[1] if data else []

    def quest_look_text(self, index):
        """The details header of a quest look: where it comes from and which NPCs the game draws with it."""
        look = self.npc_quest_looks()[index]
        records = self.characters.get("records", []) if self.characters else []
        names = [records[r]["name"] if 0 <= r < len(records) else f"record {r}" for r in look["drawn_for"]]
        base = self.report["assets"][look["pick"]]["name"].rsplit("/", 1)[-1]
        text = (f"QUEST APPEARANCE: {look['name']}, an appearance record that {look['title']} ({base}, label "
                f"{look['label']}) carries itself. The game draws the next NPC the quest creates after it with this look "
                "instead of that NPC's own npcplayerchar.dat record.")
        if names:
            text += (f"\nIn this quest it takes the place of {', '.join(names)}: the NPC the quest creates from that "
                     "record is drawn with this look, so it can be another character entirely.")
        return text + ("\nRead only: the look is quest data, so Import Character glTF is not offered. Its parts and "
                       "textures are the shared character files listed below.")

    def related_quest_look(self, index):
        """Related rows of a quest look: its quest script and the named appearances the game draws with it."""
        from . import npc_quests
        look = self.npc_quest_looks()[index]
        for label, asset_id in npc_quests.related_rows(self.report, look["scripts"], look["titles"]):
            self.related_list.insert("end", f"Quest:  {label}");self.related_targets.append(asset_id)
        records = self.characters.get("records", []) if self.characters else []
        for r in look["drawn_for"]:
            if 0 <= r < len(records):
                self.related_list.insert("end", f"In the place of:  {records[r]['name']}");self.related_targets.append(("appearance", r))

    def npc_slot_text(self, index):
        """What the free NPC pool says about a field NPC entry (npc_pool), else ''."""
        from . import npc_pool
        entry = self.characters["field_npcs"][index]
        if entry.get("unused"):
            return ("Unused NPC: no code or data of the game loads this model, so it never appears and edits to it have no "
                    "effect in game. New NPC… can copy it into a free NPC slot, which makes it appear (it shares the town NPC "
                    "skeleton and plays that slot's motions).")
        slot = next((s for s in npc_pool.slots(self.characters) if s["entry"] == index), None)
        if slot is None:
            return ""
        record = npc_pool.names(self.project, self.characters).get(slot["type"])
        group = npc_pool.GROUP_NAMES[slot["group"]].lower()
        if record:
            return (f"New NPC \"{record['name']}\" of this project (made from {record['source']} on {record['created']}). "
                    f"It uses the free slot {entry['name']} (type {slot['type']}, {group}): place it with that class in the "
                    "Placements editor, where it is listed by its name. Export / import / Replace edit it like any NPC; Undo of "
                    "its New NPC step frees the slot.")
        return (f"Free NPC slot: no quest on the disc places this class (type {slot['type']}, {group}), but the city loads "
                "its files anyway. New NPC… can give it a new model and a name; changing it otherwise changes only your "
                "project's placements of it.")

    def npc_placement_text(self, index):
        uses = self.npc_placements().get(index, [])
        if not uses:
            return "Placed by no chapter or city NPC set (a script may still spawn it)."
        places = []
        for _, _, where, _ in uses:
            if where not in places:
                places.append(where)
        return (f"Placed {len(uses)} time(s) by the NPC sets of: " + ", ".join(places[:12]) + (" …" if len(places) > 12 else "") +
                ". The Related list opens each placement.")

    def show_npc_related(self, index):
        self.related_list.delete(0, "end");self.related_targets = []
        for set_id, record, where, pos in self.npc_placements().get(index, []):
            self.related_list.insert("end", f"Placement:  {where}, NPC #{record} at ({pos[0]:.0f}, {pos[1]:.0f}, {pos[2]:.0f})")
            self.related_targets.append(("placement", set_id, record))
        if not self.related_targets:
            self.related_list.insert("end", "(not placed by any NPC set)");self.related_targets.append(None)
        npc = self.characters["field_npcs"][index]
        from . import motion_catalog as mc
        town = self.town_motions() if self.town_plays(npc) else None
        if town is not None:
            for m in town["motions"]:
                self.related_list.insert("end", f"Animation:  {mc.town_title(m)}");self.related_targets.append(("town", m["index"]))
        elif npc.get("cls") in mc.OWN_BML and npc.get("model_asset") is not None:
            parent = self.report["assets"][npc["model_asset"]]["parent"]
            for a in self.report["assets"]:
                if parent is not None and a["parent"] == parent and a["kind"] == "Ninja motion":
                    self.related_list.insert("end", f"Animation:  {a['name']} (in its own BML)")
                    self.related_targets.append(a["id"])

    def open_placement(self, set_id, record):
        """The Placements window at one record (with a project), else the set in its tab."""
        if self.project is None:
            self.go_to_asset(set_id)
            self.status.set(f"Opened the set; open or create a project and press Edit → Placements… to edit NPC #{record}")
            return
        from .quest_editor import PlacementEditor
        return PlacementEditor(self.root, self.project, set_id, lambda: (self.project_changed(), self.refresh()),
                               show_script=lambda script, label: self.view_script(label, script), select=record,
                               open_npc=self.open_npc, open_prop=self.go_to_prop)

    def open_npc(self, index):
        """Show a field NPC in the NPCs tab."""
        self.tabs.select(CATEGORIES.index("NPCs"));self.root.update()
        def pick(tries=200):
            if self.tree.exists(f"fld{index}"):
                self.tree.selection_set(f"fld{index}");self.tree.see(f"fld{index}");self.status.set("Showing the NPC model")
            elif tries > 0:
                self.root.after(50, lambda: pick(tries - 1))
        pick()

    def replaceable_npc(self):
        """The selected field NPC when its model can be replaced (BML or model-REL NPC with its own texture bank), else None."""
        if self.selected_npc is None or self.characters is None or self.selected_npc[0] != "fld":
            return None
        entry = self.characters["field_npcs"][self.selected_npc[1]]
        return entry if entry.get("kind") in ("bml", "rel") and entry.get("texture_asset") is not None and not entry.get("unused") else None

    def replace_npc(self):
        """Full model replacement of a field NPC (npc_replacement): reviewed, then applied as one Undo step."""
        entry = self.replaceable_npc()
        if entry is None or not self.project:
            return
        path = filedialog.askopenfilename(title=f"Replacement model for {entry['name']} (skinned to its exported skeleton)",
                                          filetypes=[("glTF binary", "*.glb")])
        if not path:
            return
        from . import npc_replacement, scene_import
        report, characters, project, events, generation = self.report, self.characters, self.project, self.events, self.generation
        reader = scene_import.Reader(report, project)
        self.status.set(f"Building the replacement model for {entry['name']}…")
        def work():
            try:
                events.put(("npc_replace", generation, (project, report, npc_replacement.plan(report, characters, entry, Path(path).read_bytes(), reader))))
            except Exception as error:
                events.put(("npc_replace_error", generation, str(error)))
        self.preview_pool.submit(work)

    def confirm_npc_replace(self, plan):
        from . import npc_replacement
        users = [n["name"] for n in self.characters["field_npcs"] if n["model_asset"] == plan["model"] and n["name"] != plan["npc"]]
        lines = [f"Replace the model of {plan['npc']}:", "",
                 f"• {plan['model_name']}: {plan['triangles']:,} triangles (stock {plan['stock_triangles']:,}), {plan['materials']} material(s)",
                 f"• {plan['bank_name']}: {plan['textures_added']} new texture(s)" if plan["textures_added"] else f"• {plan['bank_name']}: unchanged (stock textures reused)"]
        if users:
            lines += ["", "Also changes (same model file): " + ", ".join(users[:8])]
        if plan["notes"]:
            lines += ["", "Notes:"] + ["• " + n for n in plan["notes"][:8]]
        lines += ["", "The model keeps the NPC's skeleton, so its animations still play. One Undo step. Apply?"]
        if not messagebox.askyesno("Import Character glTF", "\n".join(lines)):
            return
        try:
            npc_replacement.apply(self.project, plan)
            self.project_changed();self.refresh()
            self.status.set(f"Replaced the model of {plan['npc']}. Save the project and build the modpack.")
        except Exception as error:
            messagebox.showerror("Import Character glTF", str(error))

    def import_character(self):
        """Constrained import of an exported character glTF (character_import): texture edits into the project."""
        if self.selected_npc is None or self.characters is None or not self.project:
            return
        from . import gltf_dialog
        answer = gltf_dialog.ask(self.root, "Import character glTF", "open",
                                 str(Path(getattr(self, "gltf_folder", None) or Path.home())) + "/",
                                 include=getattr(self, "include_animations", True))
        if not answer:
            return
        path, self.include_animations = answer
        self.gltf_folder = str(Path(path).parent)
        animations = self.include_animations
        report, characters, selected, project = self.report, self.characters, self.selected_npc, self.project
        story = self.story_character()
        if story is not None:
            # A Story Character: one custom model for its card (story_chars), no shared part file is written.
            from . import story_chars
            generation, events = self.generation, self.events
            self.status.set(f"Building the single model of {story['name']}…")
            def build():
                try:
                    events.put(("story_char", generation, (project, report, story, story_chars.plan(report, characters, story, Path(path).read_bytes()))))
                except Exception as error:
                    events.put(("character_import_error", generation, str(error)))
            self.preview_pool.submit(build)
            return
        self.status.set("Checking the glTF against the character's export…")
        replaceable = self.replaceable_npc()   # a field NPC whose whole model can be rebuilt (npc_replacement)
        def work():
            data = Path(path).read_bytes()
            try:
                self.events.put(("character_import", self.generation, character_import.plan(report, characters, data, selected, project, animations=animations)))
            except Exception as error:
                if replaceable is None or not isinstance(error, FormatError):
                    self.events.put(("character_import_error", self.generation, str(error)));return
                # edits the in-place import cannot take (a new shape): the whole model, kept on the NPC's skeleton
                from . import npc_replacement, scene_import
                try:
                    plan = npc_replacement.plan(report, characters, replaceable, data, scene_import.Reader(report, project))
                    self.events.put(("npc_replace", self.generation, (project, report, plan)))
                except Exception as second:
                    self.events.put(("character_import_error", self.generation, f"{error}\n\nAs a new model: {second}"))
        self.preview_pool.submit(work)

    def story_char_custom(self):
        """Whether the selected Story Character has a custom model in the project (Restore Asset removes it)."""
        story = self.story_character() if self.project else None
        if story is None:
            return False
        from . import story_chars
        try:
            return story_chars.model_of(self.project, story) is not None
        except Exception:
            return False

    def story_character(self):
        """The selected NPCs-tab entry when it is one of the 24 Story Characters (a card's character) or one of the
        project's new Story Character cards (story_chars.new_entry), else None."""
        if self.selected_npc is None or self.characters is None or self.selected_npc[0] not in ("npc", "scn"):
            return None
        from . import story_chars
        entry = self.npc_record(*self.selected_npc)
        return entry if entry is not None and story_chars.is_story_character(entry) else None

    def npc_record(self, kind, index):
        """The NPCs-tab entry of a row: a named appearance (npc), a field NPC (fld) or a new Story Character card (scn;
        None once the card is gone)."""
        if kind == "scn":
            from . import story_chars
            try:
                return story_chars.new_entry(self.project, self.characters, index)
            except Exception:
                return None
        if kind == "nqa":
            looks = self.npc_quest_looks()
            return looks[index]["entry"] if 0 <= index < len(looks) else None
        return self.characters["field_npcs" if kind == "fld" else "records"][index]

    def confirm_story_char(self, entry, plan):
        from . import story_chars
        have = story_chars.model_of(self.project, entry)
        lines = [f"Give {plan['name']} (Story Character card {plan['card']}) one custom model:", "",
                 f"• {plan['triangles']:,} triangles (stock parts together: {plan['stock_triangles']:,}), {plan['materials']} material(s), "
                 f"{plan['textures']} texture(s)",
                 f"• {plan['bml']}, {plan['bytes']:,} bytes, added to the modpack with caelum_story_chars.txt"]
        if have:
            lines.append(f"• replaces this character's current custom model ({have['triangles']:,} triangles)")
        if plan["notes"]:
            lines += ["", "Notes:"] + ["• " + n for n in plan["notes"][:8]]
        lines += ["", "Caelum draws this model for the card's character in battles, in place of its body, head, hair and cap. "
                      "The original part files and textures are not changed, so no other character or player changes. "
                      "The character keeps its skeleton, so its battle animations still play.",
                  "", "Not changed: the same character in the city and in story scenes, and the card and deck previews. "
                      "The 3D preview here shows the custom model.",
                  "", "One Undo step; Restore Asset removes the custom model. Apply?"]
        if not messagebox.askyesno("Import character glTF", "\n".join(lines)):
            self.status.set("Import cancelled")
            return
        def action():
            story_chars.apply(self.project, plan)
            self.status.set(f"{plan['name']} now has a custom model. Save the project and build the modpack; Undo reverts.")
        self.project_action(action, refresh=bool(entry.get("new_card")))   # (a new card's row shows its model)
        self.selection()

    def confirm_character_import(self, plan):
        files = plan.get("files", [])
        if not plan["changes"] and not files:
            self.status.set(f"{plan['target']}: no changes ({plan['unchanged_textures']} textures identical to stock); nothing imported")
            messagebox.showinfo("Import character glTF", f"No changes found for {plan['target']}. Nothing was imported.")
            return
        lines = [f"Import into {plan['target']}:", ""]
        for c in plan["changes"]:
            others = [u for u in c["users"] if u != plan["target"]]
            lines.append(f"• texture {c['texture']} ({c['material']})")
            if others:
                lines.append(f"   also changes: {', '.join(others[:8])}{' …' if len(others) > 8 else ''}")
            for note in c.get("players", []):
                lines.append(f"   also changes: {note}")
        for f in files:
            others = [u for u in f["users"] if u != plan["target"]]
            what = ", ".join(x for x in (f"{f['moved']} vertex position(s)" if f.get("moved") else "",
                                         f"{f['uvs']} UV(s)" if f.get("uvs") else "") if x)
            if f.get("motions"):
                what = f"{len(f['motions'])} motion(s) rewritten: " + "; ".join(
                    f"{name} ({joints} joint(s), {frames} frames)" for _, name, joints, frames in f["motions"][:6]) + (" …" if len(f["motions"]) > 6 else "")
            lines.append(f"• {f['asset_name']} ({f['part']}): {what}")
            if others:
                lines.append(f"   also changes: {', '.join(others[:8])}{' …' if len(others) > 8 else ''}")
            for note in f.get("players", []):
                lines.append(f"   also changes: {note}")
        if plan.get("shapes_moved"):
            lines += ["", "Proportion shape keys: the class's shared shapes in plZsmpnj.afs change, so every character and "
                          "player of this class (and head) is drawn from the edited shapes, each with its own proportions."]
        if any(f.get("motions") for f in files):
            lines += ["", "Motions: the player motion library is shared: every player and story character of the class group "
                          "(or every player, for lobby and battle motions) moves with the edited motions. Animations the file "
                          "does not have were left as they are."]
        elif plan.get("animations_considered") is False:
            lines += ["", "Animations were not read (the option was off): the motions are unchanged."]
        lines += ["", "Textures are replaced by content in the built pack; model files are replaced whole. Every character "
                      "using one changes with it. The edited files were read back and checked before this question."]
        if not messagebox.askyesno("Import character glTF", "\n".join(lines)):
            self.status.set("Import cancelled")
            return
        def action():
            count = character_import.apply(self.project, plan)
            self.status.set(f"Imported {count} change(s) for {plan['target']}. Save the project before building; Undo reverts.")
        self.project_action(action, refresh=False)

    def preview_character(self):
        if self.selected_npc is None or self.characters is None:
            return
        kind, index = self.selected_npc
        report = self.report
        self.preview_focus = None
        self.preview_generation += 1
        generation = self.preview_generation
        self.character_preview = (generation, self.selected_npc)   # redrawn after project changes (refresh_character_preview)
        if self.preview_future:
            self.preview_future.cancel()
        if kind == "fld":
            npc = self.characters["field_npcs"][index]
            self.status.set(f"Reading {npc['name']} ({npc['model_name']})…")
        else:
            recipe = self.npc_record(kind, index)
            if recipe is None:
                return
            self.status.set(f"Assembling {recipe['name']}: morphing body and head with the ported routines…")
        project = self.project
        # The animation picker (as for single models): the reference pose, then the motions the character plays
        # (character_animation.character_motions); the choice is kept per row.
        from . import character_animation as chan
        anim_key = ("chr", kind, index)
        motions = self.character_anim_motions(kind, npc if kind == "fld" else recipe)
        anim = None
        if motions:
            choice = self.anim_choice.get(anim_key, 0) % (len(motions) + 1)
            self.show_anim_bar({"id": anim_key}, motions, choice)
            anim = motions[choice - 1] if choice else None
        else:
            self.hide_anim_bar()
        town = self.town_motions() if anim is not None and anim["source"][0] == "town" else None
        anim_stamp = (chan.cache_part(anim), tuple(sorted((project.edits if project else {}).items()))) if anim else ()
        def work():
            try:
                motion = chan.decode(report, project, anim, town) if anim else None
            except Exception as error:
                motion, anim_error = None, str(error)
            else:
                anim_error = None
            try:
                if kind == "fld":
                    from . import preview_cache
                    overrides = character_assembly.npc_project_overrides(report, project, npc)
                    stamp = tuple(sorted(character_assembly.edit_stamp(overrides).items()))
                    cache_key = preview_cache.key(report,'field_npc',npc,stamp + ((('anim',) + anim_stamp,) if motion else ()))
                    def build():
                        with character_assembly.baseline(overrides):
                            def animated():
                                assembly = character_catalog.npc_assembly(report, npc)
                                return chan.animate(lambda f, textured: character_catalog.npc_mesh(
                                    report, npc, assembly=chan.posed_assembly(assembly, motion, f))[0], motion)
                            return self.animated_or_rest(lambda: character_catalog.npc_mesh(report,npc)[0], animated, motion, anim_error)
                    mesh = preview_cache.get_or_create(cache_key,build)
                    if overrides:
                        mesh = dict(mesh, edited=len(overrides))
                else:
                    from . import preview_cache
                    # The project's edits to this character's parts, proportion shapes and textures: the preview
                    # runs the game's blend over them, as a built pack gives them to the game.
                    from . import story_chars
                    custom = story_chars.model_of(project, recipe)
                    if custom:
                        # A Story Character with a custom model in the project: the preview always shows that model,
                        # never the stock parts (user 2026-11-20; the game draws it for the card in battles).
                        cache_key = preview_cache.key(report,'story_char',recipe,(custom['bml'],) + ((('anim',) + anim_stamp,) if motion else ()))
                        def build_custom():
                            data = story_chars.model_bytes(report, project, custom)
                            return self.animated_or_rest(lambda: story_chars.preview_mesh(data, recipe['name']),
                                lambda: chan.animate(lambda f, textured: story_chars.preview_mesh(data, recipe['name'], motion, f, textured), motion),
                                motion, anim_error)
                        mesh = preview_cache.get_or_create(cache_key,build_custom)
                        mesh = dict(mesh, edited=1)
                        self.events.put(("preview", generation, mesh))
                        return
                    overrides = character_assembly.project_overrides(report, project, recipe)
                    stamp = tuple(sorted((k, hashlib.sha256(v).hexdigest()) for k, v in overrides.items()))
                    cache_key = preview_cache.key(report,'character',recipe,stamp + ((('anim',) + anim_stamp,) if motion else ()))
                    def build_named():
                        assembly = character_assembly.assemble(report,recipe,overrides=overrides or None)
                        return self.animated_or_rest(lambda: character_assembly.preview(assembly,report,overrides=overrides or None),
                            lambda: chan.animate(lambda f, textured: character_assembly.preview(
                                chan.posed_assembly(assembly, motion, f), report, load_textures=textured, overrides=overrides or None), motion),
                            motion, anim_error)
                    mesh = preview_cache.get_or_create(cache_key,build_named)
                    if overrides:
                        mesh = dict(mesh, edited=len(overrides))
                self.events.put(("preview", generation, mesh))
            except Exception as error:
                self.events.put(("preview_error", generation, str(error)))
        self.preview_future = self.preview_pool.submit(work)

    def update_texture_view(self, asset):
        own_file = asset["parent"] is None and asset["name"].lower().endswith((".gvr", ".gvp"))
        if asset["kind"] != "GX texture/palette" or (asset["parent"] is None and not own_file):
            self.texture_view.show_message("Select an individual texture to preview it.")
            return
        report, project, generation, bank = self.report, self.project, self.preview_generation, asset["parent"]
        self.texture_view.show_message("Decoding texture…")
        def work():
            try:
                from .textures import image as decode_image, single_bank
                from . import palettes
                if palettes.is_asset(asset):
                    key = str(asset['id'])
                    data = project.object(project.edits[key]) if project and key in project.edits else resolve(report, asset['id'])
                    self.events.put(('preview_texture', generation, (palettes.image(data), bool(project and key in project.edits))))
                    return
                # Read-only: this thread must not snapshot stock into the project.
                if own_file or report["assets"][bank]["kind"] == "AFS archive":
                    # A loose texture (character archives pl?tex.afs): the member itself, as a one-entry bank.
                    key = str(asset["id"])
                    data = project.object(project.edits[key]) if project and key in project.edits else single_bank(resolve(report, asset["id"]))
                    result = decode_image(data, 0)
                    self.events.put(("preview_texture", generation, (result, bool(project and key in project.edits))))
                    return
                if project and str(bank) in project.edits:
                    data = project.object(project.edits[str(bank)])
                else:
                    data = resolve(report, bank)
                result = decode_image(data, asset["locator"][-1]["ordinal"])
                self.events.put(("preview_texture", generation, (result, bool(project and str(bank) in project.edits))))
            except Exception as error:
                self.events.put(("preview_texture_error", generation, str(error)))
        self.preview_future = self.preview_pool.submit(work)

    def export_gltf(self):
        if self.selected is None or self.report["assets"][self.selected]["kind"] not in ("Ninja model", "Scene render/set REL"):
            return
        asset = self.report["assets"][self.selected]
        if asset["kind"] == "Scene render/set REL":
            return self.export_scene_gltf(asset)
        if character_parts.is_part(self.report, asset):   # a Characters tab part: with provenance for Import glTF…
            return self.export_part_gltf(asset)
        found = self.card_of_model(asset["id"]) if self.card_models else None
        if found and found[0] == "Items":   # an item card's model: with its textures, its animation when it has one
            return self.export_item_gltf(*found)
        row = self.prop_motion_state(asset["id"])[0]
        if row is not None and (row.get("motion") is not None or row.get("paths") or row.get("motion_members")):
            return self.export_prop_gltf(row)   # an animated prop: on its node skeleton (prop_rig), with every motion
        if self.anim_motions(asset):   # what the 3D preview plays, the GLB carries (model_motions)
            return self.export_model_motions_gltf(asset)
        stem = asset["name"].rsplit(".", 1)[0]
        from . import gltf_dialog   # the export window (with Copy Material Fix Script)
        folder = Path(getattr(self, "gltf_folder", None) or Path.home())
        answer = gltf_dialog.ask(self.root, "Export model as glTF", "save", str(folder / (stem + ".glb")), include=False, available=False)
        if not answer:
            return
        path = answer[0];self.gltf_folder = str(Path(path).parent)
        report, project = self.report, self.project
        banks, positional = model_export.candidate_banks(report["assets"], asset)
        if self.card_banks.get(asset["id"]):   # a card's texture bank (card_models): an item's ItemTexture.afs member
            ids, positional = self.card_banks[asset["id"]]
            banks = [report["assets"][b] for b in ids]
        edits = {b["id"]: project.edits.get(str(b["id"])) for b in banks} if project else {}
        model_edit = project.edits.get(str(asset["id"])) if project else None
        card_model = self.is_object_model(asset["id"])   # faces turned to their normals (card models, props; read_model)
        self.status.set(f"Exporting {asset['name']}…")
        def work():
            try:
                # Read-only on this thread: edited banks come from project objects, stock from the disc.
                sources = [(b["name"], project.object(edits[b["id"]]) if edits.get(b["id"]) else resolve(report, b["id"])) for b in banks]
                data = project.object(model_edit) if model_edit else resolve(report, asset["id"])
                glb, info = model_export.export(data, stem, sources, positional, **({"orient": True} if card_model else {}))
                Path(path).write_bytes(glb)
                self.events.put(("gltf", self.generation, (path, info)))
            except Exception as error:
                self.events.put(("gltf_error", self.generation, str(error)))
        self.preview_pool.submit(work)

    def export_model_motions_gltf(self, asset, static=None):
        """A model with motions (the animation picker's): on its skeleton with every motion (model_motions.export_glb), or,
        with "Include animations" off, the plain model export."""
        from . import gltf_dialog, model_motions
        motions = self.anim_motions(asset)
        stem = asset["name"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        folder = Path(getattr(self, "gltf_folder", None) or Path.home())
        note = (f"With the box ticked, its {len(motions)} motion(s) come too (the ones the 3D preview plays, wherever the game keeps "
                "them), after a \"Rest pose\" animation, on the model's skeleton; Import → Animations glTF… writes edited ones "
                "back into their own files.")
        answer = gltf_dialog.ask(self.root, "Export model as glTF", "save", str(folder / (stem + ".glb")),
                                 include=getattr(self, "include_animations", True), available=True, note=note)
        if not answer:
            return
        path, include = answer
        self.include_animations = include;self.gltf_folder = str(Path(path).parent)
        report, project = self.report, self.project
        row = self.prop_row(asset["id"])
        self.status.set(f"Exporting {asset['name']}…")
        def work():
            try:
                if include:
                    glb, info = model_motions.export_glb(report, project, asset, asset["name"], row=row)
                else:
                    banks, positional = model_export.candidate_banks(report["assets"], asset)
                    edits = {b["id"]: project.edits.get(str(b["id"])) for b in banks} if project else {}
                    sources = [(b["name"], project.object(edits[b["id"]]) if edits.get(b["id"]) else resolve(report, b["id"])) for b in banks]
                    model_edit = project.edits.get(str(asset["id"])) if project else None
                    data = project.object(model_edit) if model_edit else resolve(report, asset["id"])
                    glb, info = model_export.export(data, stem, sources, positional)
                Path(path).write_bytes(glb)
                self.events.put(("character_gltf" if include else "gltf", self.generation, (path, info)))
            except Exception as error:
                self.events.put(("gltf_error", self.generation, str(error)))
        self.preview_pool.submit(work)

    def model_motion_import(self, asset):
        """Import → Animations glTF… applies: a model with motions that no other import of its tab brings back."""
        if asset.get("kind") != "Ninja model" or character_parts.is_part(self.report, asset):
            return False
        if self.card_models is not None and self.card_model_of(asset, "Creatures") is not None:
            return False
        if self.prop_animated(asset):
            return False
        return bool(self.anim_motions(asset))

    def import_model_motions(self):
        """Import → Animations glTF…: edited animations of a model exported with its motions, back into the motion files
        the game loads them from (model_motions.plan_import), confirmed as an animated prop's (one Undo step)."""
        if self.selected is None or not self.project:
            return
        asset = self.report["assets"][self.selected]
        from . import gltf_dialog, model_motions
        answer = gltf_dialog.ask(self.root, "Import animations glTF", "open", str(Path(getattr(self, "gltf_folder", None) or Path.home())) + "/",
                                 include=True, note="Brings back the animations of a model exported with Export glTF… (\"Include "
                                 "animations\" ticked): each edited one is written into the motion file it came from.")
        if not answer:
            return
        path, include = answer
        self.gltf_folder = str(Path(path).parent)
        if not include:
            messagebox.showinfo("Import animations glTF", '"Include animations" is off, so nothing is imported. Nothing was changed.')
            return
        report, project, events, generation = self.report, self.project, self.events, self.generation
        row = self.prop_row(asset["id"])
        self.status.set(f"Reading the animations of {asset['name']}…")
        def work():
            try:
                plan = model_motions.plan_import(report, project, asset, Path(path).read_bytes(), row=row)
                plan["model"] = asset["id"];plan["title"] = asset["name"]
                events.put(("prop_motions", generation, (project, report, plan)))
            except Exception as error:
                events.put(("prop_motions_error", generation, (project, str(error))))
        self.preview_pool.submit(work)

    def export_part_gltf(self, asset):
        """Characters tab: the part file as a one-part character GLB (character_parts.export) that Import glTF… takes
        back; the project's edits to the part included."""
        stem = asset["name"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        from . import gltf_dialog
        folder = Path(getattr(self, "gltf_folder", None) or Path.home())
        motions = bool(self.anim_motions(asset))
        answer = gltf_dialog.ask(self.root, "Export character part as glTF", "save", str(folder / (stem + ".glb")),
                                 include=motions and getattr(self, "include_animations", True), available=motions,
                                 note="Edit positions, normals, UVs or vertex colours and keep the topology; Import glTF… "
                                      "writes the part file back. The part's textures come from the character wearing it."
                                      + (" With the box ticked, the motions the 3D preview plays on it come too; edited ones "
                                         "are written back by Import glTF…." if motions else ""))
        if not answer:
            return
        path, include = answer[0], answer[1] and motions;self.gltf_folder = str(Path(path).parent)
        if motions:
            self.include_animations = answer[1]
        report, project = self.report, self.project
        self.status.set(f"Exporting {asset['name']}…")
        def work():
            try:
                glb, info = character_parts.export(report, project, asset, motions=include)
                Path(path).write_bytes(glb)
                self.events.put(("character_gltf", self.generation, (path, info)))
            except Exception as error:
                self.events.put(("gltf_error", self.generation, str(error)))
        self.preview_pool.submit(work)

    def import_part_gltf(self):
        """Characters tab Import glTF…: a part exported with Export glTF… (or a whole character exported from the NPCs
        tab), checked and planned by character_import (character_parts.plan), then confirmed as on the NPCs tab."""
        if self.selected is None or not self.project:
            return
        from . import gltf_dialog
        asset = self.report["assets"][self.selected]
        motions = bool(self.anim_motions(asset)) if asset.get("kind") == "Ninja model" else False
        answer = gltf_dialog.ask(self.root, "Import character part glTF", "open",
                                 str(Path(getattr(self, "gltf_folder", None) or Path.home())) + "/",
                                 include=motions and getattr(self, "include_animations", True), available=motions,
                                 note="With the box ticked, edited animations are written into the motion files they came from." if motions else "")
        if not answer:
            return
        path, animations = answer[0], answer[1] and motions;self.gltf_folder = str(Path(path).parent)
        report, project = self.report, self.project
        self.status.set("Checking the glTF against the part's export…")
        def work():
            try:
                self.events.put(("character_import", self.generation,
                                 character_parts.plan(report, project, Path(path).read_bytes(), animations=animations)))
            except Exception as error:
                self.events.put(("character_import_error", self.generation, str(error)))
        self.preview_pool.submit(work)

    def export_scene_gltf(self, asset):
        """The whole scene as one GLB for Blender (scene_roundtrip.export): geometry with re-import identities,
        textures, texture animation, sun/ambient/fog and the collision group."""
        stem = asset["name"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        from . import gltf_dialog   # the export window (with Copy Material Fix Script)
        folder = Path(getattr(self, "gltf_folder", None) or Path.home())
        answer = gltf_dialog.ask(self.root, "Export scene as glTF", "save", str(folder / (stem + ".glb")), include=False, available=False,
                                 note="The scene's texture animations, sun, ambient light, fog and collision are included.")
        if not answer:
            return
        path = answer[0];self.gltf_folder = str(Path(path).parent)
        report, project = self.report, self.project
        self.status.set(f"Exporting the whole scene {asset['name']}…")
        def work():
            try:
                from . import scene_roundtrip, scene_parts
                glb, info = scene_roundtrip.export(report, asset, project)
                scene_parts.atomic_bytes(path, glb)
                info["textures_embedded"] = info.get("textures_embedded", [])
                self.events.put(("gltf", self.generation, (path, info)))
            except Exception as error:
                self.events.put(("gltf_error", self.generation, str(error)))
        self.preview_pool.submit(work)
    def edit_scene_culling(self):
        if self.project is None or self.selected is None:return
        from .scene_culling_window import SceneCullingWindow
        self.project_action(lambda: SceneCullingWindow(self.root,self.project,self.selected,
                            lambda:(self.project_changed(),self.refresh())))

    def import_scene(self):
        """The whole edited scene from Blender (scene_roundtrip.plan): reviewed, then applied as one Undo step."""
        if self.project is None or self.selected is None:return
        report,asset_id,project=self.report,self.selected,self.project
        from . import scene_sky
        sky=self.sky_model(report['assets'][asset_id])
        if report['assets'][asset_id]['kind']!='Scene render/set REL' and not sky:return
        path=filedialog.askopenfilename(title='Sky GLB' if sky else 'Scene model GLB',filetypes=[('Binary glTF','*.glb')])
        if not path:return
        from . import scene_import,scene_roundtrip
        reader=scene_import.Reader(report,project)
        events,generation=self.events,self.generation
        self.status.set('Comparing the scene with the game data…')
        def work():
            try:
                with Path(path).open('rb') as stream:data=stream.read(scene_import.MAX_FILE+1)
                if len(data)>scene_import.MAX_FILE:raise ValueError('Scene GLB exceeds 128 MiB')
                if sky or scene_sky.is_model_glb(data):   # a sky (or any GX model) on its skeleton: the scene's sky files
                    plan=scene_sky.plan(report,project,asset_id,data)
                else:plan=scene_roundtrip.plan(report,asset_id,data,reader)
                events.put(('scene_import',generation,(project,report,plan)))
            except Exception as error:events.put(('scene_import_error',generation,(project,str(error))))
        self.preview_pool.submit(work)

    def replace_prop(self):
        """Import Model GLB…: a model back from Blender. A GX model (.gj file or BML model member): the model is rebuilt with
        its texture bank only when the GLB's meshes differ from a fresh export, and the edited animation is written; a
        chunk prop (.nj, animation only)."""
        if self.project is None or self.selected is None:return
        report,asset_id,project=self.report,self.selected,self.project
        if report['assets'][asset_id]['kind']!='Ninja model':return
        from .prop_replacement import GX_NAMES
        if not report['assets'][asset_id]['name'].lower().endswith(GX_NAMES):   # chunk props: their animation only
            return self.import_prop_motions()
        row,decodes,_=self.prop_motion_state(asset_id)
        if row is None and self.anim_motions(report['assets'][asset_id]):   # a GX model with motions outside the Props tab
            from . import model_motions
            try:row=model_motions.prop_row(report,report['assets'][asset_id],project=project);decodes=True
            except Exception:row=None
        moving=row is not None and (row.get('motion') is not None or bool(row.get('motion_members')))
        include=False
        if moving:   # an animated model: skinned to its skeleton, with its motion
            from . import gltf_dialog
            answer=gltf_dialog.ask(self.root,'Model GLB from Blender','open',str(Path(getattr(self,'gltf_folder',None) or Path.home()))+'/',
                                   include=getattr(self,'include_animations',True) and decodes,available=decodes,
                                   note='Skin the model to the skeleton of Export glTF… (bones model_000, …) to keep its parts moving with the '
                                        'motion; an unskinned model is drawn by the root node alone.'+(' With the box ticked, the animation you '
                                        'edited in the same file is written too. A model you did not change stays as it is.' if decodes else ''))
            if not answer:return
            path,include=answer;self.gltf_folder=str(Path(path).parent)
            if decodes:self.include_animations=include
        else:
            path=filedialog.askopenfilename(title='Model GLB from Blender',filetypes=[('Binary glTF','*.glb')])
        if not path:return
        from . import scene_import,prop_replacement
        reader=scene_import.Reader(report,project)
        events,generation=self.events,self.generation
        bank_id,users=self.prop_bank(asset_id)   # Props tab: a shared or loader-opened texture list
        self.status.set('Compiling replacement prop, materials and textures…')
        def work():
            try:
                with Path(path).open('rb') as stream:data=stream.read(scene_import.MAX_FILE+1)
                if len(data)>scene_import.MAX_FILE:raise ValueError('Replacement GLB exceeds 128 MiB')
                from . import prop_rig
                animated=moving
                if animated:   # the model as exported (meshes, materials, images): keep it, write only the animation
                    from .scene_sky import geometry_key
                    fresh,_=prop_rig.export(report,project,row,motions=False)
                    if geometry_key(data)==geometry_key(fresh):
                        if not (include and decodes):raise FormatError('The model in this file is the prop as it is, and "Include animations" is off: nothing to import')
                        plan=prop_rig.plan_motions(report,row,data,project);plan['model']=asset_id
                        events.put(('prop_motions',generation,(project,report,plan)));return
                rig=animated and prop_rig.is_skinned(data)
                plan=prop_replacement.plan(report,asset_id,data,reader,bank_id=bank_id,users=users,rig=rig)
                if moving and not rig:
                    plan['notes']=list(plan['notes'])+['This GLB has no skin: the whole model is drawn by the root node, so only the root\'s '
                                                       'part of the motion moves it. Model on the skeleton of Export glTF… to keep the parts moving.']
                plan['motion_files']=[];plan['motion_rows']=[]
                if include and rig:
                    motions=prop_rig.plan_motions(report,row,data,project)
                    if motions['refusals']:raise FormatError('Some animations cannot be written: '+'; '.join(motions['refusals'][:4]))
                    plan['motion_files']=motions['files'];plan['motion_rows']=motions['rows']
                events.put(('prop_replace',generation,(project,report,plan)))
            except Exception as error:events.put(('prop_replace_error',generation,(project,str(error))))
        self.preview_pool.submit(work)

    def confirm_prop_replace(self,plan):
        from . import prop_replacement
        rig=plan.get('rig')
        drawn=(f'drawn by {rig["nodes_drawn"]} node(s) of the stock {plan["nodes"]}-node tree, each part following its bone' if rig else
               f'drawn by the root of the stock {plan["nodes"]}-node tree')
        lines=[f'Replace {plan["target"]}:',f'new model {plan["triangles"]:,} triangles, {plan["meshes"]} draw list(s), {drawn}.',
               f'{plan["materials"]} material(s); {plan["textures"]} new texture(s) appended to {plan["bank_name"]}.','']
        if rig and rig['mixed_triangles']:
            lines+=[f'{rig["mixed_triangles"]:,} triangle(s) have corners on different bones; each follows the bone most of its corners use '
                    '(GX props move whole triangles with one node).','']
        if plan.get('motion_rows'):
            lines+=['Edited animation written too:']+[f'• {name}: {joints} bone(s) changed, {frames} frames' for _,name,joints,frames in plan['motion_rows'][:8]]+['']
        if plan['notes']:lines+=['Conversion notes:']+['• '+n for n in plan['notes'][:12]]+['']
        lines+=['Model, textures'+(' and motion' if plan.get('motion_files') else '')+' form one Undo step. Apply?']
        if not messagebox.askyesno('Import Model GLB','\n'.join(lines)):return
        try:
            triangles=prop_replacement.apply(self.project,plan)
            self.refresh()
            if self.category()=='Props':self.go_to_prop(plan['model'])
            self.status.set(f'Replaced {plan["target"]} with {triangles:,} triangles; save the project and build the modpack')
        except Exception as error:messagebox.showerror('Import Model GLB',str(error))

    def model_import_owner(self,asset):
        """The one Import action a Ninja model gets, so a model never shows two import buttons (audit 2026-11-25):
        'sky' (Import Sky GLB…), 'creature' (a creature card's chunk model: Import Creature GLB…), 'item' (the item
        card imports), 'model' (a GX model or an animated prop: Import Model GLB…), 'part' (a character part: Import
        glTF…), 'animations' (any other model with motions: Import Animations glTF…), or None."""
        if asset.get('kind')!='Ninja model' or not self.report:return None
        key=(id(self.report),asset['id'],id(self.card_models),id(getattr(self,'props',None)))
        cache=self.__dict__.setdefault('import_owner_cache',{})
        if key not in cache:
            name=asset['name'].lower()
            creature=self.card_model_of(asset,'Creatures') if self.card_models is not None else None
            from .prop_replacement import GX_NAMES,bml_member,packed_member,packed_bank
            # a packed GX model only with a known texture file (an item model no item uses has none)
            gx=name.endswith(GX_NAMES) and (asset['depth']==0 or bml_member(asset) or (packed_member(asset) and packed_bank(self.report,asset) is not None))
            if self.sky_model(asset):owner='sky'
            elif creature is not None and not name.endswith('.gj'):owner='creature'
            elif self.card_models is not None and self.card_model_of(asset,'Items') is not None:owner='item'
            elif gx or creature is not None or self.prop_animated(asset):owner='model'
            elif character_parts.is_part(self.report,asset):owner='part'
            elif self.model_motion_import(asset):owner='animations'
            else:owner=None
            cache[key]=owner
        return cache[key]

    # ---- a project's new creature cards (custom_cards): Custom Creatures / Custom Sounds ----
    def custom_row(self, kinds=("creature", "sound"), changed=False):
        """('creature', card) or ('sound', card, sound id) for a selected Custom Creatures / Custom Sounds row (changed:
        only when the card has its own model / that sound has a replacement), else None."""
        if not self.report or self.project is None:
            return None
        row = getattr(self, "custom_selection", None)   # set by selection(): button checks run per row, so no Tk call here
        if row is None or row[0] not in kinds:
            return None
        if changed:
            from . import custom_cards
            try:
                record = custom_cards.card(self.project, row[1])
            except FormatError:
                return None
            if row[0] == "creature" and not record.get("skin"):
                return None
            if row[0] == "sound" and not any(s["id"] == row[2] for s in record.get("sounds") or ()):
                return None
        return row

    def show_custom_creature(self, card):
        from . import custom_cards, card_models
        try:
            record = custom_cards.card(self.project, card)
        except FormatError as error:
            self.write_details(str(error));self.update_controls();return
        names = card_models.card_names(self.report, self.project)
        row = custom_cards.base_row(self.report, record)
        assets = self.report["assets"]
        model = assets[row["model"]] if row.get("model") is not None else None
        own = custom_cards.model_bytes(self.project, record)
        sounds = custom_cards.sounds(self.project, record) if not row.get("class") in () else []
        changed = sum(1 for s in sounds if s["replace"])
        fields = [("Card", f"#{card:03d} {record.get('name_en', '')} (new: added by this project)"),
                  ("Based on", card_models.title(names, record["base"])),
                  ("Figure class", row["class"]),
                  ("Model", custom_cards.model_text(record)),
                  ("Sounds", f"{changed} of {len(sounds)} its own (Audio > Custom Sounds)"),
                  ("Working with it", "Export Creature glTF… saves this card's figure on its skeleton (its own model, else the "
                                      "base card's). Import Creature GLB… makes a GLB rigged to that skeleton this card's own model: "
                                      "a new file in the pack, so the base card and every other card keep theirs. Use Base Model "
                                      "drops it again. Textures come with the GLB.")]
        self.show_fields(fields)
        self.related_list.delete(0, "end");self.related_targets = []
        self.related_list.insert("end", f"Card:  #{card:03d} {record.get('name_en', '')}");self.related_targets.append(("card", card))
        self.related_list.insert("end", f"Base creature:  {card_models.title(names, record['base'])}");self.related_targets.append(("card_model", "Creatures", record["base"]))
        self.related_list.insert("end", "Sounds:  Custom Sounds");self.related_targets.append(("custom_sounds", card))
        self.selected = row["model"] if model is not None and self.model_import_owner(model) == "creature" else None
        self.preview_override = (row["model"], own[0], own[1]) if own and self.selected is not None else None
        self.update_controls()
        if self.selected is not None:
            self.schedule_auto_preview(self.preview)

    def go_to_custom_card(self, what, card):
        """Custom Creatures row (Creatures) or the card's first Custom Sounds row (Audio)."""
        tab = "Creatures" if what == "custom_creature" else "Audio"
        self.tabs.select(CATEGORIES.index(tab));self.root.update()
        if self.search.get():
            self.search.set("")
        self.refresh()
        if what == "custom_creature":
            target = f"ccr{card}"
        else:
            target = next((iid for iid in self.all_tree_rows() if iid.startswith(f"csd{card}_")), None)
        if target and self.tree.exists(target):
            self.tree.see(target);self.tree.selection_set(target);self.selection()

    def all_tree_rows(self, parent=""):
        for iid in self.tree.get_children(parent):
            yield iid
            yield from self.all_tree_rows(iid)

    def export_custom_creature(self):
        card = self.custom_row(("creature",))[1]
        from . import custom_cards, gltf_dialog
        record = custom_cards.card(self.project, card)
        stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in record.get("name_en", "")) or f"card{card}"
        folder = Path(getattr(self, "gltf_folder", None) or Path.home())
        answer = gltf_dialog.ask(self.root, "Export creature as skinned glTF", "save", str(folder / (stem + ".glb")),
                                 include=getattr(self, "include_animations", True))
        if not answer:
            return
        path, self.include_animations = answer
        self.gltf_folder = str(Path(path).parent)
        project, include = self.project, self.include_animations
        self.status.set(f"Exporting {record.get('name_en', '')}…")
        def work():
            try:
                glb, info = custom_cards.export_glb(project, card, motions=include)
                Path(path).write_bytes(glb)
                self.events.put(("character_gltf", self.generation, (path, info)))
            except Exception as error:
                self.events.put(("gltf_error", self.generation, str(error)))
        self.preview_pool.submit(work)

    def import_custom_creature(self):
        card = self.custom_row(("creature",))[1]
        from . import custom_cards, figure_skins, gltf_dialog
        record = custom_cards.card(self.project, card)
        answer = gltf_dialog.ask(self.root, f"Import {record.get('name_en', '')}", "open",
                                 str(Path(getattr(self, "gltf_folder", None) or Path.home())) + "/", include=False, available=False,
                                 note="A model rigged to the skeleton of Export Creature glTF… (keep the bones; any shape, new "
                                      "textures). It becomes this card's own model, a new file in the pack: the base card keeps its own.")
        if not answer:
            return
        path, _ = answer;self.gltf_folder = str(Path(path).parent)
        project, generation, events = self.project, self.generation, self.events
        self.status.set(f"Building the own model of {record.get('name_en', '')}…")
        def work():
            try:
                skin = figure_skins.import_model(project, record["base"], Path(path).read_bytes(), Path(path).name)
                events.put(("custom_model", generation, (project, card, skin)))
            except Exception as error:
                events.put(("card_replace_error", generation, str(error)))
        self.preview_pool.submit(work)

    def confirm_custom_model(self, card, skin):
        from . import custom_cards, new_cards
        try:
            record = dict(custom_cards.card(self.project, card))
        except FormatError as error:
            messagebox.showerror("Import Creature GLB", str(error));return
        lines = [f"Give #{card:03d} {record.get('name_en', '')} its own model ({skin.get('title', 'imported model')}):", "",
                 f"• new files in the pack: {', '.join(skin['files'])}",
                 "• the base card and every other card keep their model", "", "One Undo step. Apply?"]
        if not messagebox.askyesno("Import Creature GLB", "\n".join(lines)):
            return
        try:
            record["skin"] = skin;new_cards.add(self.project, record)
        except Exception as error:
            messagebox.showerror("Import Creature GLB", str(error));return
        self.project_changed();self.refresh();self.go_to_custom_card("custom_creature", card)
        self.status.set(f"#{card:03d} {record.get('name_en', '')} has its own model. Save the project and build the modpack.")

    def restore_custom_model(self):
        row = self.custom_row(("creature",), changed=True)
        if row is None:
            return
        from . import custom_cards
        try:
            custom_cards.restore_model(self.project, row[1])
        except FormatError as error:
            messagebox.showerror("Use Base Model", str(error));return
        self.project_changed();self.refresh();self.go_to_custom_card("custom_creature", row[1])
        self.status.set("The card draws its base card's model again (Undo brings its own back).")

    def stop_custom_sound(self):
        playing = getattr(self, "custom_play", None)
        self.custom_play = None
        if playing:
            try:playing[0].close()
            except Exception:pass
            playing[1].cleanup()
        return bool(playing)

    def play_custom_sound(self):
        row = self.custom_row(("sound",))
        if row is None:
            return
        playing = getattr(self, "custom_play", None)
        again = playing and not playing[0].stopped() and playing[2] == row
        self.stop_custom_sound()
        if again:
            return
        from . import custom_cards, audio_backend
        import tempfile
        try:
            data = custom_cards.sound_wav(self.project, row[1], row[2])
            folder = tempfile.TemporaryDirectory(prefix="caelum_custom_sound_")
            path = Path(folder.name) / "sound.wav";path.write_bytes(data)
            player = audio_backend.create("caelum_custom_sound")
            self.custom_play = (player, folder, row)
            player.open(path);player.play()
        except Exception as error:
            self.stop_custom_sound()
            messagebox.showinfo("Play", str(error))

    def export_custom_sound(self):
        row = self.custom_row(("sound",))
        if row is None:
            return
        from . import custom_cards
        path = filedialog.asksaveasfilename(title="Save the sound as WAV", defaultextension=".wav",
                                            initialfile=f"card{row[1]}_{row[2]:X}.wav", filetypes=[("WAV sound", "*.wav")])
        if not path:
            return
        try:
            Path(path).write_bytes(custom_cards.sound_wav(self.project, row[1], row[2]))
            self.status.set(f"Saved {path}")
        except Exception as error:
            messagebox.showerror("Export WAV", str(error))

    def import_custom_sound(self):
        row = self.custom_row(("sound",))
        if row is None:
            return
        from . import custom_cards
        path = filedialog.askopenfilename(title="A sound for the new card", filetypes=[("WAV sound", "*.wav"), ("All files", "*.*")])
        if not path:
            return
        try:
            self.stop_custom_sound()
            custom_cards.import_sound(self.project, row[1], row[2], Path(path).read_bytes(), Path(path).name)
        except (FormatError, OSError) as error:
            messagebox.showerror("Import WAV", str(error));return
        self.project_changed();self.refresh()
        if self.tree.exists(f"csd{row[1]}_{row[2]}"):
            self.tree.see(f"csd{row[1]}_{row[2]}");self.tree.selection_set(f"csd{row[1]}_{row[2]}");self.selection()
        self.status.set(f"The card plays {Path(path).name} for sound 0x{row[2]:X}. Save the project and build the modpack.")

    def restore_custom_sound(self):
        row = self.custom_row(("sound",), changed=True)
        if row is None:
            return
        from . import custom_cards
        try:
            self.stop_custom_sound()
            custom_cards.set_sound(self.project, row[1], row[2], None)
        except FormatError as error:
            messagebox.showerror("Use Base Sound", str(error));return
        self.project_changed();self.refresh()
        if self.tree.exists(f"csd{row[1]}_{row[2]}"):
            self.tree.see(f"csd{row[1]}_{row[2]}");self.tree.selection_set(f"csd{row[1]}_{row[2]}");self.selection()
        self.status.set(f"Sound 0x{row[2]:X} is the base creature's again.")

    def sky_model(self,asset):
        """Import Sky GLB… applies: a scene's sky model (Scene/<stem>s.gj)."""
        from . import scene_sky
        try:return bool(self.report) and scene_sky.is_sky(self.report,asset)
        except Exception:return False

    def confirm_sky_import(self,plan):
        from . import scene_sky
        if not plan['files']:
            self.status.set(f'{plan["sky"]}: nothing changed');return
        lines=[f'Import into the sky of {plan["target"]}:','']+['• '+line for line in scene_sky.summary(plan)]
        if plan['notes']:lines+=['','Notes:']+['• '+n for n in plan['notes'][:10]]
        lines+=['','All of this is one Undo step. Apply?']
        if not messagebox.askyesno('Import Sky GLB',chr(10).join(lines)):return
        try:
            count=scene_sky.apply(self.project,plan)
            self.refresh();self.status.set(f'Imported the sky of {plan["target"]} ({count} file(s)). Save the project and build the modpack.')
        except Exception as error:messagebox.showerror('Import Sky GLB',str(error))

    def confirm_scene_import(self,plan):
        if plan.get('kind')=='scene_sky':
            self.confirm_sky_import(plan);return
        from . import scene_roundtrip
        parts=scene_roundtrip.summary(plan)
        if not parts:
            self.status.set(f'{plan["target"]}: nothing changed');return
        lines=[f'Import into {plan["target"]}:','']+['• '+p for p in parts]
        if plan['shared_users']:lines+=['','Shared geometry: edits also change '+', '.join(plan['shared_users'][:8])+(f' (+{len(plan["shared_users"])-8} more)' if len(plan['shared_users'])>8 else '')]
        if plan['lighting']:
            from . import scene_lighting
            b=scene_lighting.binding_for(self.report,plan['target'])
            if b.get('lobby') is not None:
                lines+=['',"The light and fog become this lobby's own (caelum_lobby_lights.bin): no other lobby changes. Only Caelum players see them."]
            else:
                lines+=['','The light and fog records are shared with: '+', '.join(scene_lighting.shared_names(b)[:8])]
        if plan['notes']:lines+=['','Notes:']+['• '+n for n in plan['notes'][:10]]
        lines+=['','All of this is one Undo step. Apply?']
        if not messagebox.askyesno('Import Scene GLB',chr(10).join(lines)):return
        try:
            scene_roundtrip.apply(self.project,plan)
            self.refresh();self.status.set(f'Imported {plan["target"]}: '+'; '.join(parts)+'. Save the project and build the modpack.')
        except Exception as error:messagebox.showerror('Import Scene GLB',str(error))
    def spawn_points(self, project=None):
        """{scene asset id: spawns} (scene_spawns) from the disc's placement sets, cached per catalog; with a project,
        read through its edits (not cached)."""
        from . import scene_spawns
        from .scene_import import Reader
        if project is not None:
            return scene_spawns.spawns(self.report, Reader(self.report, project))
        if getattr(self, "spawn_cache", (None,))[0] is not self.report:
            try:table = scene_spawns.spawns(self.report, Reader(self.report))
            except Exception:table = {}
            self.spawn_cache = (self.report, table)
        return self.spawn_cache[1]

    def has_spawn(self, asset):
        if asset["kind"] != "Scene render/set REL" or asset.get("depth", 0) or not self.report:
            return False
        return asset.get("id") in self.spawn_points()

    def preview_spawn(self):
        """Preview 3D, starting zoomed in on the scene's spawn area (scene_spawns.focus) instead of the whole scene."""
        if self.selected is None:
            return
        from . import scene_spawns
        points = self.spawn_points(self.project).get(self.selected, [])
        if not points:
            messagebox.showinfo("No spawn area", "No quest or lobby placement set puts a player spawn (TObjPlayerSet) in this scene.")
            return
        focus = scene_spawns.focus(points)
        self.preview(focus)
        spawn = focus["spawn"]
        self.status.set(f"Loading the spawn area: {spawn['count']} spawn point(s) around ({spawn['centre'][0]:.0f}, {spawn['centre'][1]:.0f}, {spawn['centre'][2]:.0f})…")

    def bml_members(self, bml_id):
        """The Ninja model members of a BML archive, in file order (what the BML's ◀ ▶ preview steps through)."""
        kids = [a for a in self.report["assets"] if a["parent"] == bml_id and a["kind"] == "Ninja model"]
        kids.sort(key=lambda a: a["locator"][-1].get("offset", 0))
        return [a["id"] for a in kids]

    def bml_step(self, delta):
        bml_id, index = self.bml_preview
        if bml_id is None or bml_id != self.selected:
            return
        count = len(self.bml_members(bml_id))
        if count:
            self.bml_preview = (bml_id, (index + delta) % count)
            self.preview()

    def hide_bml_bar(self):
        self.orbit.hide_title = False
        if self.bml_bar.winfo_manager():
            self.bml_bar.place_forget()

    # ---- animation picker ----
    def anim_motions(self, asset):
        """The motions that fit a model (model_motions.motions_for), looked up once per model."""
        project = self.project   # a project's added or edited model and motions (a custom lobby's sky)
        key = (id(self.report), asset["id"], project.edits.get(str(asset["id"])) if project is not None else None)
        if key not in self.anim_cache:
            from . import model_motions
            try:
                self.anim_cache[key] = model_motions.motions_for(self.report, asset, project=project)
            except Exception:
                self.anim_cache[key] = []
        return self.anim_cache[key]

    def character_anim_motions(self, kind, entry):
        """The motions the animation picker offers for an NPCs-tab row (character_animation.character_motions), looked
        up once per row and project state."""
        project = self.project
        key = (id(self.report), "chr", kind, entry.get("new_card") or entry.get("index") if kind != "fld" else entry.get("cls"),
               entry.get("model_asset"), entry.get("name"), tuple(sorted(project.edits.items())) if project is not None else None)
        if key not in self.anim_cache:
            from . import character_animation
            try:
                self.anim_cache[key] = character_animation.character_motions(
                    self.report, project, kind, entry, library=self.motion_library() if kind != "fld" else None,
                    town=self.town_motions() if kind == "fld" else None)
            except Exception:
                self.anim_cache[key] = []
        return self.anim_cache[key]

    @staticmethod
    def animated_or_rest(rest, animated, motion, error=None):
        """The animated mesh; when the motion cannot be shown (or did not decode: error), the rest pose with the reason
        (OrbitView prints animation_error), as the single-model previews do."""
        if motion is not None:
            try:
                return animated()
            except (FormatError, ValueError, IndexError, KeyError) as failed:
                error = str(failed)
        mesh = rest()
        return dict(mesh, animation_error=error) if error else mesh

    def hide_anim_bar(self):
        self.anim_shown = (None, [], 0)
        self.orbit.hide_stats = False
        if self.anim_bar.winfo_manager():
            self.anim_bar.place_forget()

    def show_anim_bar(self, asset, motions, choice):
        self.anim_shown = (asset["id"], motions, choice)
        # One short line (the axis widget stays visible to its left): the reference pose or "Motion x of y: name".
        if choice == 0:
            self.anim_text = "Reference pose"
        else:
            self.anim_text = f"Motion {choice} of {len(motions)}: {motions[choice - 1]['name']}"
        self.anim_label.configure(text=self.anim_text)
        self.anim_pause.configure(text="▶" if self.orbit.anim_paused_at is not None else "⏸")
        for button in (self.anim_pause, self.anim_copy):
            button.state(["!disabled"] if choice else ["disabled"])
        self.anim_bar.place(relx=0, rely=1, x=100, y=-6, anchor="sw");self.anim_bar.lift()   # right of the axis widget
        self.orbit.hide_stats = True   # the bar covers the vertex / triangle / texture count

    def anim_step(self, delta):
        model_id, motions, choice = self.anim_shown
        if model_id is None:
            return
        if choice and self.orbit.anim_paused_at is not None and self.orbit.animation is not None:
            self.orbit.step_frame(delta)   # paused: ◀ ▶ step through the frames
            return
        self.anim_choice[model_id] = (choice + delta) % (len(motions) + 1)
        if isinstance(model_id, tuple) and model_id[0] == "chr":   # an NPCs-tab character (preview_character)
            self.preview_character()
        else:
            self.preview()

    def anim_toggle(self):
        paused = self.orbit.anim_paused_at is None
        self.orbit.set_paused(paused)
        self.anim_pause.configure(text="▶" if paused else "⏸")

    def anim_copy_name(self):
        model_id, motions, choice = self.anim_shown
        if choice:
            name = motions[choice - 1]["name"]
            self.root.clipboard_clear();self.root.clipboard_append(name)
            self.status.set(f"Copied {name}")


    def preview(self, focus=None):
        if self.selected is None:
            return
        self.preview_focus = focus   # camera start for the next "preview" event (OrbitView.apply_focus)
        report, asset_id = self.report, self.selected
        asset = report["assets"][asset_id]
        if asset["kind"] == "BML archive":   # one model member at a time, stepped with the ◀ ▶ bar
            members = self.bml_members(asset_id)
            if not members:
                self.hide_bml_bar()
                self.orbit.load({"placeholder": "This BML file holds no 3D model (only motions or textures)."})
                return
            if self.bml_preview[0] != asset_id:
                self.bml_preview = (asset_id, 0)
            index = self.bml_preview[1] % len(members)
            asset_id = members[index];asset = report["assets"][asset_id]
            self.bml_label.configure(text=f"Model {index + 1} of {len(members)}: {asset['name']}")
            for button in (self.bml_prev, self.bml_next):
                button.state(["!disabled"] if len(members) > 1 else ["disabled"])
            self.bml_bar.place(relx=0.5, y=6, anchor="n");self.bml_bar.lift()
            self.orbit.hide_title = True   # the bar covers the view's title line
        else:
            self.hide_bml_bar()
        anim = None
        if asset["kind"] == "Ninja model" and (asset_id not in self.card_banks or asset_id in getattr(self, "card_bank_motions", ())):
            motions = self.anim_motions(asset)
            if motions:
                choice = self.anim_choice.get(asset_id, 0) % (len(motions) + 1)
                self.show_anim_bar(asset, motions, choice)
                anim = motions[choice - 1] if choice else None
            else:
                self.hide_anim_bar()
        else:
            self.hide_anim_bar()
        preview_project = self.project
        model_version = preview_project.edits.get(str(asset_id)) if preview_project else None
        override = getattr(self, "preview_override", None)   # a new card's own model (custom_cards): (asset, model, gvm)
        override = override if override and override[0] == asset_id else None
        if override:
            import hashlib
            model_version = "own:" + hashlib.sha256(override[1] + (override[2] or b"")).hexdigest()
            anim = None;self.hide_anim_bar()
        if asset["kind"] not in PREVIEW_KINDS:
            messagebox.showinfo("Select model", "Select a decoded model member, supported data REL or scene collision resource. Archives must be expanded in the catalog first.")
            return
        self.preview_generation += 1
        generation = self.preview_generation
        if self.preview_future:
            self.preview_future.cancel()
        self.status.set("Loading 3D preview…")
        textured = None;scene_reader=None
        cache_report=report
        if asset['kind'] in ('Scene render/set REL','Scene collision REL'):
            from .scene_import import Reader
            scene_reader=Reader(report,preview_project)
            if preview_project is not None and not Path(report['source']).is_file():
                cache_report={**report,'source':str(preview_project.catalog_path)}
        if asset["kind"] in ("Ninja model", "Scene render/set REL"):
            project = self.project
            banks, positional = model_export.candidate_banks(report["assets"], asset)
            if self.card_banks.get(asset_id):   # a card's texture bank (card_models): an item's ItemTexture.afs member
                ids, positional = self.card_banks[asset_id]
                banks = [report["assets"][b] for b in ids]
            edits = {b["id"]: project.edits.get(str(b["id"])) for b in banks} if project else {}
            textured = banks, positional, edits, project
        card_model = self.is_object_model(asset_id)
        from . import props
        pose_motion = props.preview_motion(report, asset)
        motion_version = preview_project.edits.get(str(pose_motion['id'])) if preview_project and pose_motion else None
        anim_asset = report["assets"][anim["id"]] if anim else None
        anim_version = preview_project.edits.get(str(anim["id"])) if preview_project and anim else None
        def work():
            try:
                from . import preview_cache
                dependencies = ((asset['sha256'],model_version),)+(tuple((b['sha256'],textured[2].get(b['id'])) for b in textured[0]) if textured else ())
                if pose_motion is not None:
                    dependencies += (('prop_motion_last', pose_motion['sha256'], motion_version),)
                if anim_asset is not None:
                    dependencies += (('animation', anim_asset['sha256'], anim_version, anim.get('chunk'), anim.get('town')),)
                cache_key = preview_cache.key(cache_report,'model',(asset['sha256'],asset['locator']),dependencies+((('card_model',),) if card_model else ()))
                mesh = preview_cache.get_or_create(cache_key,decode)
                self.events.put(("preview", generation, mesh))
            except Exception as error:
                self.events.put(("preview_error", generation, str(error)))
        def decode():
            mesh = reason = None
            if asset['kind']=='Scene collision REL':
                from .scene_collision import Collision
                return Collision(scene_reader.read(asset_id),asset['name']).preview()
            if textured:
                banks, positional, edits, project = textured
                try:
                    # The glTF exporter's readers and texture lookup, including edited project banks.
                    sources = [(b['name'],scene_reader.read(b['id'])) for b in banks] if scene_reader else [(b["name"], project.object(edits[b["id"]]) if edits.get(b["id"]) else resolve(report, b["id"])) for b in banks]
                    if override and override[2] is not None:sources = [("own textures", override[2])] + sources
                    from .prop_rig import _current as project_bytes
                    data = override[1] if override else scene_reader.read(asset_id) if scene_reader else preview_project.object(model_version) if model_version else project_bytes(report,preview_project,asset_id)
                    # card models: faces turned to their normals (passed only then, so the plain call stays unchanged)
                    options = {"orient": True} if card_model else {}
                    if anim_asset is not None:
                        # the animation picker's motion: frame 0 with every sampled frame (OrbitView plays them)
                        from . import model_motions
                        from .prop_rig import _current as project_bytes   # a custom lobby's sky motion: its template's
                        try:
                            # a PlyMotionData chunk (model_motions rule 5) is decoded from the library, else the .njm
                            motion_data = (model_motions.decoded_motion(report, preview_project, anim) if anim.get('chunk') is not None or anim.get('town') is not None else
                                           preview_project.object(anim_version) if anim_version else project_bytes(report, preview_project, anim_asset['id']))
                            mesh = model_motions.animated_mesh(data, sources, positional, motion_data, orient=card_model)
                        except Exception as error:
                            mesh = None;anim_error = str(error)
                        else:
                            anim_error = None
                    else:
                        mesh = anim_error = None
                    if pose_motion is not None and mesh is None:
                        from .prop_rig import preview_groups
                        motion_data = preview_project.object(motion_version) if motion_version else resolve(report, pose_motion['id'])
                        options['groups'] = preview_groups(data, motion_data, orient=card_model)
                    if mesh is None:
                        groups, images, _ = model_export.textured(data, sources, positional, **options)
                        mesh = model_export.preview_mesh(groups, images)
                        if anim_error:
                            mesh["animation_error"] = anim_error
                    if card_model:
                        mesh["cull"] = False   # card figures, items and props: drawn unculled (Frame_End) or with mixed windings
                except Exception as error:
                    if scene_reader:raise
                    mesh, reason = None, str(error)
            if mesh is None:
                try:
                    mesh = mesh_preview(report, asset_id)
                except Exception:
                    if reason:
                        raise FormatError(reason) from None
                    raise
            return mesh
        self.preview_future = self.preview_pool.submit(work)

    def open_report(self):
        name = filedialog.askopenfilename(filetypes=[("Modkit audit", "*.json")])
        if name:
            self.load_report(name)

    def load_report(self, name):
        if self.scanning:
            messagebox.showinfo("Scan running", "Wait for or cancel the active scan before opening an audit.")
            return
        try:
            if not self.leave_project():
                return
            path = Path(name)
            if path.stat().st_size > 128 * 1024 * 1024:
                raise ValueError("Audit report exceeds size limit")
            self.accept_report(json.loads(path.read_text(encoding="utf-8")))
        except Exception as error:
            messagebox.showerror("Cannot open audit", str(error))

    def output_path(self, title, extension):
        if not self.report or self.scanning:
            messagebox.showinfo("Complete a scan", "Open a completed audit or finish scanning first.")
            return None
        name = filedialog.asksaveasfilename(title=title, defaultextension=extension)
        if not name:
            return None
        target = Path(name).resolve()
        if target == Path(self.report["source"]).resolve():
            messagebox.showerror("Read-only source", "The source disc cannot be an output destination.")
            return None
        return target

    def save_report(self):
        path = self.output_path("Save complete inventory/audit", ".json")
        if path:
            try:
                atomic_json(path, self.report)
                self.status.set(f"Audit saved: {path}")
            except Exception as error:
                messagebox.showerror("Save failed", str(error))

    def export_raw(self):
        if self.selected is None:
            return
        path = self.output_path("Export selected raw asset", ".bin")
        if path:
            try:
                if getattr(self, "imported_selection", None):
                    from . import modpack_import
                    row = modpack_import.load(self.project)['entries'][self.imported_selection]
                    data = modpack_import.entry_bytes(self.project, row)
                else:
                    data = self.project.asset_bytes(self.selected) if self.project else resolve(self.report, self.selected, fresh=True)
                with path.open("xb") as output:
                    output.write(data)
                self.status.set(f"Raw asset exported: {path}")
            except Exception as error:
                messagebox.showerror("Export failed", str(error))

    def close(self):
        if not self.leave_project():
            return
        self.cancel.set()
        self.cancel_poll()
        self.stop_mcp()
        self.player.shutdown()
        self.preview_pool.shutdown(wait=False, cancel_futures=True)
        from .asset_service import service
        service.close_thread()
        from . import preview_cache
        preview_cache.clear()
        self.root.destroy()

    def switch_language(self, code):
        """Language menu: save the choice and rebuild the window in that language at once, keeping the open disc,
        project (unsaved edits included) and tab. Other Modkit windows close (their edits are already in the
        project)."""
        from . import i18n
        if code == i18n.current():
            return
        if self.scanning:
            self.language.set(i18n.current())
            messagebox.showinfo("Language", "Wait until the disc scan finishes, then choose the language again.")
            return
        i18n.save_language(code)
        i18n.set_language(code)
        report, project, tab, remember = self.report, self.project, self.category(), self.remember_disc
        root = self.root
        serving = self.mcp is not None and self.mcp.running
        self.stop_mcp()   # the server belongs to this window; the rebuilt one starts its own
        self.cancel_poll()
        try:
            self.player.shutdown()
        except Exception:
            pass
        self.preview_pool.shutdown(wait=False, cancel_futures=True)
        for child in list(root.winfo_children()):
            child.destroy()
        root.config(menu="")
        app = Modkit(root)
        app.remember_disc = remember
        if report:
            app.accept_report(report)
        if project:
            app.project = project
            app.project_changed()
        if serving:
            app.start_mcp()
        if tab in CATEGORIES:
            app.tabs.select(CATEGORIES.index(tab))
            app.refresh()
        app.status.set(f"Interface language: {i18n.LANGUAGES[code]}")
        root.modkit = app
        return app

    def project_changed(self):
        from . import npc_pool
        npc_pool.publish_names(self.project, self.characters)   # placement lists show new NPCs by name
        if self.project:
            meta = self.project.state["metadata"]
            self.project_label.set(f"{meta['name']} {'● Unsaved' if self.project.dirty else '· Saved'} · {len(self.project.edits)} modified assets · {self.project.root}")
        else:
            self.project_label.set("No project open · Use Project → New Project after opening a disc or audit")

    def leave_project(self):
        if self.project and self.project.dirty:
            answer = messagebox.askyesnocancel("Unsaved project", "Save project changes before continuing?")
            if answer is None:
                return False
            if answer and not self.save_project():
                return False
        self.project = None
        self.project_changed()
        return True

    def character_preview_shown(self):
        """True while the 3D view shows the selected character (no other preview or selection since)."""
        shown = getattr(self, "character_preview", None)
        return bool(shown and shown[0] == self.preview_generation and shown[1] == self.selected_npc and shown[1])

    def project_action(self, action, refresh=True):
        try:
            if not self.project or self.scanning:
                raise ValueError("Open or create a project and finish indexing first.")
            redraw = self.character_preview_shown()
            npc = getattr(self, "selected_npc", None)
            result = action()
            self.project_changed()
            if refresh:
                selected = self.selected
                keep = self.tree.selection()[0] if self.tree.selection() else None
                self.refresh()
                if keep and keep.startswith(("msc", "slt", "grpaud", "anc")) and self.tree.exists(keep):
                    self.tree.selection_set(keep)
                    self.tree.see(keep)
                    self.selection()
                elif selected is not None and self.tree.exists(str(selected)):
                    self.tree.selection_set(str(selected))
                    self.selection()
                elif npc and self.tree.exists(f"{npc[0]}{npc[1]}"):
                    # the character list was rebuilt: keep the selected character
                    self.tree.selection_set(f"{npc[0]}{npc[1]}")
                    self.tree.see(f"{npc[0]}{npc[1]}")
                    self.selection()
            if redraw and getattr(self, "selected_npc", None) == npc:
                self.preview_character()   # the preview follows the project's edits (import, Undo, Redo)
            return result
        except Exception as error:
            console_log.error("Project operation failed: %s", error, exc_info=True)
            self.project_changed()
            messagebox.showerror("Project operation failed", str(error))

    def metadata_form(self, callback):
        import re
        values = self.project.state["metadata"] if self.project else {"name": "My Mod", "author": "Mod Author", "version": "1.0"}
        window = tk.Toplevel(self.root)
        window.title("Modpack settings")
        window.columnconfigure(1, weight=1)
        fields = {}
        # Version: a number only (digits, one decimal point), so Auto-increment version can add 0.1
        numeric = (window.register(lambda text: re.fullmatch(r"[0-9]{0,9}(\.[0-9]{0,9})?", text) is not None), "%P")
        for row, key in enumerate(("name", "author", "version")):
            ttk.Label(window, text=key.title()).grid(row=row, column=0, padx=12, pady=8, sticky="w")
            fields[key] = tk.StringVar(value=values[key])
            entry = ttk.Entry(window, textvariable=fields[key], width=45)
            if key == "version":
                entry.configure(validate="key", validatecommand=numeric)
            entry.grid(row=row, column=1, padx=12, pady=8, sticky="ew")
        fields["auto_version"] = tk.BooleanVar(value=bool(values.get("auto_version", False)))
        ttk.Checkbutton(window, text="Auto-increment version", variable=fields["auto_version"]).grid(
            row=3, column=1, padx=12, pady=(0, 6), sticky="w")
        ttk.Separator(window).grid(row=4, column=0, columnspan=2, sticky="ew", padx=12, pady=(6, 2))
        ttk.Label(window, text="Optional: leave these blank if you don't need them.", foreground="#555").grid(
            row=5, column=0, columnspan=2, padx=12, pady=(2, 4), sticky="w")
        ttk.Label(window, text="Website (optional)").grid(row=6, column=0, padx=12, pady=6, sticky="w")
        fields["website"] = tk.StringVar(value=values.get("website", ""))
        ttk.Entry(window, textvariable=fields["website"], width=45).grid(row=6, column=1, padx=12, pady=6, sticky="ew")
        ttk.Label(window, text="Region (optional)").grid(row=7, column=0, padx=12, pady=6, sticky="w")
        disc = (self.report or {}).get("identity", {}).get("region", "pal")
        fields["pack_region"] = tk.StringVar(value=values.get("pack_region", ""))
        ttk.Combobox(window, textvariable=fields["pack_region"], values=list(PACK_REGIONS), state="readonly", width=12).grid(
            row=7, column=1, padx=12, pady=6, sticky="w")
        ttk.Label(window, text="Server keys (optional)").grid(row=8, column=0, padx=12, pady=6, sticky="w")
        fields["server_keys"] = tk.StringVar(value=values.get("server_keys", ""))
        ttk.Entry(window, textvariable=fields["server_keys"], width=45).grid(row=8, column=1, padx=12, pady=6, sticky="ew")
        notes = ttk.Label(window, wraplength=430, justify="left", foreground="#555", text=(
            "Version: a number such as 1.0 (digits and one decimal point). Auto-increment version adds 0.1 each time "
            "Build Modpack builds the pack (1.0, 1.1, 1.2, ...); a version you type here is used as typed for the next build.\n\n"
            "Website: shown with the pack in Caelum's Mods page.\n\n"
            f"Region: Leave it blank to use this disc's region ({disc.upper()}). Or use \"any\" to create a modpack that works in "
            "all regions.\n\nScenes, COM (AI) settings, most models, textures and audio are the same on every disc, so packs that "
            "only change those can use \"any\". However, cards, text, battle maps, story scripts and some 2D screens differ between "
            "regions, and Build Modpack lets you know when a pack that changes them is not set to its own region.\n\n"
            "Server keys: to make a server modpack, which works only on your server (never offline), paste the server's public "
            "key (Teaserv shows it when it starts; several keys: separate them with commas). Build Modpack then also writes "
            "<name>_server.zip and shows the line for the server's caelum-server-keys.txt. The pack's secret key is kept in this "
            "project's server-pack.key: back it up. Copying the ZIP stops it from working on other servers, but nothing can stop "
            "someone who modifies the game from extracting files from memory. Leave it blank for an ordinary modpack."))
        notes.grid(row=9, column=0, columnspan=2, padx=12, pady=(0, 6), sticky="nsew")
        window.rowconfigure(9, weight=1)   # the notes take the window's extra room and wrap to its width
        def rewrap(event):
            width = max(event.width - 4, 120)
            if abs(int(str(notes.cget("wraplength")) or 0) - width) > 2:notes.configure(wraplength=width)
        notes.bind("<Configure>", rewrap)
        window.notes = notes
        def apply():
            try:
                meta = {key: field.get().strip() if key in ("website", "pack_region", "server_keys", "version") else field.get() for key, field in fields.items()}
                Project.metadata(**meta, region=self.report["identity"]["region"])
                if self.project and meta["version"] != values["version"]:
                    meta["version_edited"] = True   # typed by the user: the next build uses it as typed
                callback(meta)
                self.project_changed()
                window.destroy()
            except Exception as error:
                messagebox.showerror("Cannot apply settings", str(error), parent=window)
        buttons = ttk.Frame(window);buttons.grid(row=10, column=0, columnspan=2, pady=12)
        ttk.Button(buttons, text="Apply", command=apply).pack(side="left", padx=8)
        ttk.Button(buttons, text="Cancel", command=window.destroy).pack(side="left", padx=8)
        window.transient(self.root)
        window.grab_set()
        return window, fields

    def new_project(self, then=None):
        if not self.report or self.scanning:
            messagebox.showinfo("Open a disc", "Open a disc first.")
            return
        if not self.leave_project():
            return
        directory = filedialog.asksaveasfilename(title="Choose a NEW project folder", defaultextension="")
        if directory:
            def created(meta):
                extra = {k: meta.pop(k) for k in ("website", "pack_region", "server_keys", "auto_version") if k in meta}
                self.project = Project.create(directory, self.report, **meta)
                if any(extra.values()):
                    self.project.state["metadata"].update(extra);self.project.save()
                # Project.create reloads its catalog. Share that live catalog so
                # files added by wizards appear immediately, as on project open.
                self.accept_report(self.project.report)
                remember_project(self.project.root)
                if then:
                    self.root.after(0, then)
            self.metadata_form(created)

    def with_project(self, label, command):
        """Run an edit action; without a project, explain and offer to create one first, then continue."""
        if self.project is not None:
            return command()
        if self.scanning or not self.report:
            return
        name = label.rstrip("…")
        if messagebox.askyesno("Create a project?",
                               f"{name} works inside a project: a folder where the Modkit keeps your edits and copies of the original files "
                               "(the disc itself is never changed).\n\nCreate a new project now?\n\n"
                               "Choose No to cancel; an existing project can be opened from Project → Open Project…."):
            self.new_project(then=command)

    def open_project(self):
        if self.scanning:
            return
        path = filedialog.askopenfilename(title="Open Modkit project", filetypes=[("Modkit project", "project.caelum-modkit.json")])
        if path:
            self.open_project_folder(Path(path).parent)

    def open_project_folder(self, folder):
        console_log.info("Open project: %s", folder)
        """Open a project. Its catalog is brought up to date from the current scan of the same disc, or from the
        disc's saved index (a quick cached load, or one rescan after a Modkit update); a scan already running
        is adopted when it finishes."""
        if not self.leave_project():
            return
        try:
            project = Project(Path(folder))
        except Exception as error:
            messagebox.showerror("Cannot open project", str(error))
            return
        from .formats import FormatError
        current = self.report if not self.scanning else None
        adopted = False
        if current is not None:
            try:
                project.refresh_catalog(current);adopted = True
            except FormatError:
                pass
        self.project = project
        self.accept_report(project.report)
        self.project_changed()
        remember_project(project.root)
        if not adopted and not self.scanning and Path(project.report["source"]).is_file():
            self.start_scan(project.report["source"])

    def fill_recent(self):
        """Rebuild Project → Open Recent each time it opens: project name and folder, newest first."""
        menu = self.recent_menu
        menu.delete(0, "end")
        rows = read_recent_projects()
        for folder in rows:
            try:
                name = json.loads((Path(folder) / "project.caelum-modkit.json").read_text(encoding="utf-8"))["metadata"]["name"]
            except (OSError, ValueError, KeyError, TypeError):
                name = Path(folder).name
            menu.add_command(label=f"{name}  —  {folder}", command=lambda f=folder: self.open_project_folder(f))
        if rows:
            menu.add_separator()
            menu.add_command(label="Clear Recent", command=lambda: write_recent_projects([]))
        else:
            menu.add_command(label="(no recent projects)", state="disabled")

    def reveal_project_folder(self):
        if not self.project:
            return
        from .build_window import open_folder
        try:
            open_folder(self.project.root, itself=True)
        except OSError as error:
            messagebox.showerror("Cannot open project folder", str(error))

    def save_project(self):
        def action():
            self.project.save()
            self.status.set("Project saved. Stock snapshots and history retained.")
            return True
        return self.project_action(action, refresh=False)

    def clear_undo_history(self):
        """File -> Clear Undo History: after a warning that it cannot be undone, keep the current state as the only
        Undo step, save the project and delete the files only older (or redone) steps used (Project.clear_history)."""
        if not self.project or self.scanning:
            return
        try:
            count, size = self.project.history_objects()
        except Exception as error:
            messagebox.showerror("Clear Undo History", str(error));return
        steps = len(self.project.state["history"]) - 1
        if steps == 0 and count == 0:
            messagebox.showinfo("Clear Undo History", "This project has no Undo history to clear.")
            return
        lines = ["Clear the Undo history of this project?", "",
                 f"• {steps:,} Undo/Redo step(s) are removed; the project keeps its current state.",
                 f"• {count:,} old file(s) that only those steps use are deleted from the project folder ({size / (1 << 20):,.1f} MB).",
                 "• The project is saved first, unsaved changes included." if self.project.dirty else "• The project is saved.",
                 "", "This cannot be undone: afterwards Undo cannot go back to earlier versions of your edits.", "",
                 "Clear the history?"]
        if not messagebox.askyesno("Clear Undo History", "\n".join(lines), icon="warning", default="no"):
            self.status.set("Undo history kept")
            return
        def action():
            deleted, freed = self.project.clear_history()
            self.status.set(f"Undo history cleared: {deleted:,} file(s) deleted, {freed / (1 << 20):,.1f} MB freed. The project is saved.")
            return True
        self.project_action(action, refresh=False)

    def save_project_as(self):
        """Project -> Save Project As…: the whole project (unsaved edits and Undo history included) into a new or empty
        folder, which is the open project from then on (Project.save_as); the old folder keeps its last save."""
        if not self.project or self.scanning:
            return
        folder = filedialog.askdirectory(title="Save project as: choose a new, empty folder", mustexist=False)
        if not folder:
            return
        old = self.project.root
        try:
            moved = self.project.save_as(folder)
        except Exception as error:
            messagebox.showerror("Save Project As", str(error));return
        self.project = moved
        remember_project(moved.root)
        self.project_changed()
        self.status.set(f"Project saved to {moved.root}; changes now go there ({old} keeps its last save).")

    def pack_settings(self):
        if self.project:
            self.metadata_form(lambda meta: self.project.state["metadata"].update(meta))

    def rebind_project(self):
        if self.project:
            path = filedialog.askopenfilename(title="Rebind the same source disc")
            if path:
                self.project_action(lambda: self.project.rebind(path))

    def build_project(self):
        if not self.project:
            return
        # An existing ZIP may be chosen (the dialog asks before replacing it): an older build of the pack is replaced
        console_log.info("Build Modpack: project %s (unsaved changes: %s)", self.project.root, self.project.dirty)
        path = filedialog.asksaveasfilename(title="Build the modpack ZIP", defaultextension=".zip", filetypes=[("Modpack", "*.zip")])
        if not path:
            console_log.info("Build Modpack: no ZIP chosen; nothing built")
        if path:
            if self.scanning:
                messagebox.showerror("Build Modpack", "Wait until indexing finishes.");return
            # The build runs in a worker behind a modal window with a progress bar (build_window.BuildWindow); the
            # project cannot change while it runs. After a successful build its Test in Caelum button starts Caelum
            # straight into the game with this modpack (testing.launch).
            from .build_window import BuildWindow
            def done(ok, summary):
                console_log.info("Build Modpack finished (%s): %s", {True: "built", None: "cancelled"}.get(ok, "failed"), summary)
                if ok:
                    self.status.set(summary)
                self.project_changed()
            console_log.info("Build Modpack: opening the build window for %s", path)
            BuildWindow(self.root, self.project, path, done)

    def has_2d_preview(self, asset):
        """Assets the 2D preview shows a picture of: textures of the Textures tab (update_texture_view) and, on the
        Cards tab, the selected card row's artwork (show_card_art: its largest version)."""
        if asset["kind"] == "GX texture/palette" and asset.get("category") == "Textures":
            return True
        return asset["kind"] == "Card definitions" and self.card_row() is not None

    def copy_preview_image(self):
        """Export -> Copy to Clipboard: the 2D preview's picture as it is shown (the project's edit when there is one;
        a card's largest artwork cropped to the part the game draws), at its own size, no checkerboard."""
        from . import clipboard_image
        image = self.texture_view.image if self.viewport is self.texture_view else None
        if image is None:
            messagebox.showinfo("Copy to Clipboard", "The 2D preview has no picture to copy yet: " + (self.texture_view.message or ""))
            return
        try:
            clipboard_image.copy(image)
        except Exception as error:
            messagebox.showerror("Copy to Clipboard", str(error));return
        what = "card artwork (its largest version)" if self.card_row() is not None else "texture"
        self.status.set(f"Copied the {what} to the clipboard ({image.width}x{image.height}).")

    def export_png(self):
        if self.selected is None or not self.project:
            messagebox.showinfo("Select texture", "Open a project and select an individual texture.")
            return
        path = filedialog.asksaveasfilename(title="Export texture PNG", defaultextension=".png")
        if path:
            def action():
                from .textures import image
                bank, index = self.project.texture_target(self.selected)
                preview = image(self.project.bank_bytes(bank), index)
                with Path(path).open("xb") as output:
                    preview.save(output, format="PNG")
                self.status.set(f"PNG exported: {path}")
            self.project_action(action, refresh=False)

    def import_png(self):
        if self.selected is None or not self.project:
            messagebox.showinfo("Select texture", "Open a project and select an individual texture.")
            return
        path = filedialog.askopenfilename(title="Import matching-size PNG", filetypes=[("PNG", "*.png")])
        if path:
            def action():
                self.project.import_texture(self.selected, path)
                self.status.set("Texture imported. Save the project before building. Undo or Restore Bank can revert it.")
            self.project_action(action)

    def history_action(self, action):
        self.project_action(lambda: getattr(self.project, action)())

    def restore_bank(self):
        story = self.story_character() if self.selected is None else None
        if story is not None and self.project:
            from . import story_chars
            def action():
                if story_chars.remove(self.project, story):
                    self.status.set(f"Removed the custom model of {story['name']}; its original parts are drawn again. Undo is available.")
            self.project_action(action, refresh=bool(story.get("new_card")))
            self.selection()
            return
        if self.selected is not None:
            from .battle_maps import kind
            spec=kind(self.report["assets"][self.selected])
            restored=self.project_action(lambda:(self.project.revert(self.selected),True)[1])
            if restored and spec:
                self.status.set((f"Restored map edits and selection index for language {spec[1].upper()}" if spec[0]=="index" else
                                 "Restored map and its selection-index entry")+" · Undo is available; changes are not saved yet.")

    def edit_cards(self):
        if not self.project or self.selected is None:
            messagebox.showinfo("Select cards", "Open a project and select its card definition table in Cards.")
            return
        def action():
            asset = self.report["assets"][self.selected]
            if asset["kind"] != "Card definitions":
                raise ValueError("Select the card definition table in the Cards tab")
            asset_id = asset["id"] if asset["depth"] > 0 else next(
                a["id"] for a in self.report["assets"] if a["parent"] == asset["id"] and a["kind"] == "Card definitions")
            from .card_editor import CardEditor
            def changed():
                self.project_changed()
                self.refresh()
            if self.card_models is None:
                self.card_model_catalog()   # ready for the window's Open Model button soon
            editor = CardEditor(self.root, self.project, asset_id, changed, model_tab=self.card_model_tab,
                                open_model=lambda card: self.go_to_card_model(self.card_model_tab(card), card))
            card = self.card_row()   # a Cards-tab card row: open the window at that card (new cards: row new<id>)
            row = None if card is None else f"new{card}" if self.selected_new_card else str(card)
            if row is not None and editor.tree.exists(row):
                editor.tree.selection_set(row);editor.tree.see(row);editor.select()
        self.project_action(action, refresh=False)

    def edit_card_text(self):
        if not self.project or self.selected is None:
            messagebox.showinfo("Select card text", "Open a project and select a TextCard language file in Text.")
            return
        def action():
            asset = self.report["assets"][self.selected]
            if asset["kind"] != "Card text":
                raise ValueError("Select a TextCard language file in Text")
            from .text_editor import TextEditor
            TextEditor(self.root, self.project, asset["id"], lambda: (self.project_changed(), self.refresh()))
        self.project_action(action, refresh=False)

    def edit_ui_text(self):
        if not self.project or self.selected is None:
            messagebox.showinfo("Select UI text", "Open a project and select a decoded Text<Language>.pr2 or .pr3 in Text.")
            return
        def action():
            asset = self.report["assets"][self.selected]
            if not text_archive.kind(asset):
                raise ValueError("Select a decoded Text<Language>.pr2 or .pr3 in Text")
            from .ui_text_editor import UiTextEditor
            UiTextEditor(self.root, self.project, asset["id"], lambda: (self.project_changed(), self.refresh()))
        self.project_action(action, refresh=False)

    def view_script(self, label=None, asset_id=None):
        from .quest_script import is_script
        asset_id = self.selected if asset_id is None else asset_id
        if asset_id is None or not is_script(self.report["assets"][asset_id]):
            return
        from .quest_script_window import ScriptWindow
        try:
            return ScriptWindow(self.root, self.report, self.project, asset_id, label, lambda: (self.project_changed(), self.refresh()),
                                open_flags=lambda flag: self.view_flags(flag))
        except Exception as error:
            messagebox.showerror("Script", str(error))

    def view_chapter(self, asset_id=None):
        from .chapter_descriptor import is_descriptor
        asset_id = self.selected if asset_id is None else asset_id
        if asset_id is None or not is_descriptor(self.report["assets"][asset_id]):
            return
        from .chapter_window import ChapterWindow
        try:
            return ChapterWindow(self.root, self.report, self.project, asset_id, lambda: (self.project_changed(), self.refresh()))
        except Exception as error:
            messagebox.showerror("Chapter", str(error))

    def view_story_graph(self):
        from .story_graph_window import StoryGraphWindow
        try:
            return StoryGraphWindow(self.root, self.report, self.project, open_chapter=lambda asset_id: self.view_chapter(asset_id),
                                    open_script=lambda asset_id, label: self.view_script(label, asset_id))
        except Exception as error:
            messagebox.showerror("Story graph", str(error))

    def new_chapter(self, mode="story"):
        """New Quest… (Quests tab): a story chapter or a Free Battle quest (chapter_wizard); New Free Battle Quest…
        (Battles tab): the wizard on its Free Battle path."""
        if self.project is None or self.scanning:
            messagebox.showinfo("New Quest", "Open or create a project first (and let indexing finish): a new quest is part of a project.")
            return
        from .chapter_wizard import ChapterWizard
        def done(asset_id, plan):
            self.project_changed()
            self.refresh()
            if self.tree.exists(str(asset_id)):
                self.tree.selection_set(str(asset_id));self.tree.see(str(asset_id));self.selection()
            if plan.get("kind") == "battle":   # listed in Battles
                self.tabs.select(CATEGORIES.index("Battles"));self.root.update();self.refresh()
                if self.tree.exists(str(asset_id)):
                    self.tree.selection_set(str(asset_id));self.tree.see(str(asset_id));self.selection()
                self.status.set(f"Added download quest {plan['number']} ({len(plan['files'])} language files). Export → Download "
                                "Quest (.mnm)… writes it for the server; Undo removes it.")
                return
            self.status.set(f"Added {plan['files'][0][0]} and its scripts and sets. Edit them here like any chapter; "
                            "save the project before building. Undo removes the chapter.")
        try:
            return ChapterWizard(self.root, self.report, self.project, on_done=done, mode=mode)
        except Exception as error:
            messagebox.showerror("New Quest", str(error))

    def edit_download_quest(self):
        if not self.project or self.selected is None:
            return
        def action():
            from .download_quest_window import DownloadQuestWindow
            DownloadQuestWindow(self.root, self.project, self.selected, lambda: (self.project_changed(), self.refresh()))
        self.project_action(action, refresh=False)

    def export_download_quest(self):
        """Export → Download Quest (.mnm)…: every language of the selected download quest into a folder the user picks
        (a server category folder; a category.json is written when it has none)."""
        if not self.project or self.selected is None:
            return
        from tkinter import filedialog
        from . import download_quests
        asset = self.report["assets"][self.selected]
        match = download_quests.PATH.fullmatch(asset["name"])
        files = download_quests.project_maps(self.project).get(int(match[1])) if match else None
        if not files:
            return
        folder = filedialog.askdirectory(parent=self.root, title="Server map category folder (system/ep3/maps/<category>)",
                                         initialdir=getattr(self, "download_quest_folder", None) or str(Path.home()))
        if not folder:
            return
        self.download_quest_folder = folder
        try:
            maps = {lang: download_quests.current(self.project, a["id"]) for lang, a in files.items()}
            written = download_quests.export(maps, folder, category_name=Path(folder).name)
        except Exception as error:
            messagebox.showerror("Export Download Quest", str(error));return
        messagebox.showinfo("Export Download Quest", "Wrote:\n" + "\n".join(str(p) for p in written) +
                            "\n\nRestart the server (Teaserv / newserv) to list it. A category.json made here uses VisibilityFlags 15 "
                            "(Download quests and the online battle list).")

    def import_modpack(self):
        if self.project is None or self.scanning:return
        from .modpack_import_window import ImportWindow
        def done(result):
            self.report = self.project.report
            self.project_changed();self.refresh()
        return ImportWindow(self.root, self.project, on_done=done)

    def convert_plus_mod(self):
        """File > Convert Plus Mod…: the Episode III Plus mod files as project edits (plus_mod_window, one Undo step)."""
        if self.project is None or self.scanning:return
        from .plus_mod_window import PlusModWindow
        def done(result):
            self.report = self.project.report
            self.project_changed();self.refresh()
        return PlusModWindow(self.root, self.project, on_done=done)

    def selected_new_story_card(self):
        from . import new_cards
        ident = self.card_row()
        card = next((c for c in new_cards.load(self.project) if c['id'] == ident), None) if self.project and ident is not None else None
        return card is not None and new_cards.is_story(card)

    def renumber_custom_card(self):
        """Change Card Number…: the selected new card under another free number (new_cards.renumber, one Undo step)."""
        if self.project is None or self.scanning or not getattr(self, "selected_new_card", False):return
        ident = self.card_row()
        from . import new_cards
        card = next((c for c in new_cards.load(self.project) if c['id'] == ident), None)
        if card is None:return
        free = [i for i in new_cards.free_ids(self.project) if i != ident]
        if not free:
            messagebox.showinfo("Change Card Number", "No card number is free.", parent=self.root);return
        suggestion = next((i for i in free if i > ident), free[0])
        import textwrap
        from .i18n import tr_text
        # The dialog's label does not wrap: short lines, and the free numbers in rows of ten after the new card's.
        shown = [i for i in free if i > ident][:40] or free[:40]
        rows = [", ".join(str(i) for i in shown[k:k + 10]) for k in range(0, len(shown), 10)]
        more = len(free) - len(shown)
        explain = textwrap.fill(tr_text("Its text, artwork, model and sounds move with it. Two modpacks that add a card of the "
                                        "same number cannot both be enabled in Caelum, so give each pack's cards numbers of "
                                        "their own."), 60)
        text = simpledialog.askstring(
            "Change Card Number",
            f"#{ident} {card.get('name_en', '')}\n\n{explain}\n\n" + tr_text("Free numbers:") + "\n" + "\n".join(rows)
            + (f"\n… (+{more})" if more > 0 else "") + "\n\n" + tr_text("New number:"),
            initialvalue=str(suggestion), parent=self.root)
        if not text:return
        try:
            new = int(text.strip(), 0)
            result = new_cards.renumber(self.project, ident, new)
        except ValueError:
            messagebox.showerror("Change Card Number", f"{text!r} is not a card number", parent=self.root);return
        except Exception as error:
            messagebox.showerror("Change Card Number", str(error), parent=self.root);return
        self.project_changed();self.refresh()
        if self.tree.exists(f"crn{new}"):
            self.tree.see(f"crn{new}");self.tree.selection_set(f"crn{new}");self.selection()
        moved = [f"{result['art']} artwork file(s)"] if result["art"] else []
        if result["decks"]:moved.append(f"{len(result['decks'])} COM deck(s)")
        self.status.set(f"#{ident} {card.get('name_en', '')} is now card {new}" + (f" ({', '.join(moved)} moved with it)" if moved else "")
                        + ". Save the project and build the modpack.")

    def delete_custom_card(self):
        if self.project is None or self.scanning or not getattr(self, "selected_new_card", False):return
        ident = self.card_row()
        from . import new_cards
        card = next((c for c in new_cards.load(self.project) if c['id'] == ident), None)
        if card is None:return
        if not messagebox.askyesno("Delete Card", f"Delete custom card #{ident} {card['name_en']} and its artwork, model and sounds? Its card slot will become available again. You can undo this.", parent=self.root):return
        try:
            new_cards.remove(self.project, ident)
            self.selected_new_card = False
            self.project_changed();self.refresh()
        except Exception as error:messagebox.showerror("Delete Card", str(error), parent=self.root)

    def new_card(self):
        if self.project is None or self.scanning:
            messagebox.showinfo("New Card", "Open or create a project first: a new card is part of a project.")
            return
        from .card_wizard import CardWizard
        def done(card):
            self.project_changed()
            self.refresh()
            if card:
                if self.category() == "Cards" and self.tree.exists(f"crn{card['id']}"):   # shown in Custom cards
                    self.tree.selection_set(f"crn{card['id']}");self.tree.see(f"crn{card['id']}");self.selection()
                self.status.set(f"Added the new card #{card['id']} \"{card['name_en']}\" (Cards tab > Custom cards). Save the "
                                "project and build the modpack to use it in Caelum; Undo removes it.")
        try:
            return CardWizard(self.root, self.report, self.project, on_done=done)
        except Exception as error:
            messagebox.showerror("New Card", str(error))

    def view_stages(self):
        if not self.report or self.scanning:
            return
        from .stages_window import StagesWindow
        def changed():
            self.project_changed()
            self.refresh()
        try:
            return StagesWindow(self.root, self.report, self.project, open_asset=self.go_to_asset, on_change=changed)
        except Exception as error:
            messagebox.showerror("Stages", str(error))

    def new_scene(self):
        if self.project is None or self.scanning:
            messagebox.showinfo("New Scene", "Open or create a project first: a new scene is part of a project.")
            return
        from .scene_wizard import SceneWizard
        from . import new_scenes
        def done(stage):
            self.project_changed()
            self.refresh()
            if stage is not None:
                self.status.set(f"New scene on stage {stage} (Scene/{new_scenes.SLOTS[stage]}n.rel in this tab). Save the project "
                                "and build the modpack to fight on it in Caelum; Undo reverts it.")
        try:
            return SceneWizard(self.root, self.report, self.project, on_done=done)
        except Exception as error:
            messagebox.showerror("New Scene", str(error))

    def new_city(self):
        if self.project is None or self.scanning:
            messagebox.showinfo("New City", "Open or create a project first: a new city is part of a project.")
            return
        from .city_wizard import CityWizard
        def done(stem):
            self.project_changed()
            self.refresh()
            if stem is not None and self.tree.exists(f"sgc{stem}"):
                self.tree.selection_set(f"sgc{stem}");self.tree.see(f"sgc{stem}");self.selection()
                self.status.set(f"New city {stem} (City scenes > Custom cities). Choose it for a chapter in the Quests tab "
                                "(View Chapter…, City scene). Undo removes it.")
        try:
            return CityWizard(self.root, self.report, self.project, on_done=done)
        except Exception as error:
            messagebox.showerror("New City", str(error))

    def selected_lobby(self):
        """Custom lobby selected as a group or through one of its files."""
        if self.project is None or self.category() != "Scenes":
            return None
        from . import new_lobbies
        selected = self.tree.selection()
        what, number = self.scene_groups.get(selected[0], (None, None)) if selected else (None, None)
        if what != "lobby":
            asset = self.report["assets"][self.selected] if self.selected is not None else None
            found = new_lobbies.lobby_of(asset["name"]) if asset else None
            number = found[0] if found else None
        try:
            return number if number in new_lobbies.load(self.project) else None
        except FormatError:
            return None

    def rename_lobby(self):
        from . import new_lobbies
        number = self.selected_lobby()
        if number is None or self.scanning:
            return
        current = new_lobbies.load(self.project)[number][2]
        name = simpledialog.askstring("Rename Lobby", "Lobby name in the teleporter menu:",
                                      initialvalue=current, parent=self.root)
        if name is None or name.strip() == current:
            return
        try:
            new_lobbies.rename(self.project, number, name)
        except (FormatError, OSError) as error:
            messagebox.showerror("Rename Lobby", str(error), parent=self.root)
            return
        self.project_changed()
        self.refresh()
        iid = f"sgl{number}"
        if self.tree.exists(iid):
            self.tree.selection_set(iid);self.tree.see(iid);self.selection()
        self.status.set("Lobby renamed. Save the project and rebuild the modpack. Update the lobby name on your server too. Undo is available.")

    def new_lobby(self):
        if self.project is None or self.scanning:
            messagebox.showinfo("New Lobby", "Open or create a project first: a new lobby is part of a project.")
            return
        from .lobby_wizard import LobbyWizard
        def done(number):
            self.project_changed()
            self.refresh()
            if number is not None and self.tree.exists(f"sgl{number}"):
                self.tree.selection_set(f"sgl{number}");self.tree.see(f"sgl{number}");self.selection()
                self.status.set(f"New lobby {number} (Lobby scenes > Custom Lobbies). Save the project and build the modpack; "
                                "the server lists it (Teaserv: system/caelum-lobbies.txt). Undo removes it.")
        try:
            return LobbyWizard(self.root, self.report, self.project, on_done=done)
        except Exception as error:
            messagebox.showerror("New Lobby", str(error))

    def edit_jukebox(self):
        if self.project is None or self.scanning:
            messagebox.showinfo("Edit Jukebox", "Open or create a project first: the jukebox settings are part of a project.")
            return
        from .jukebox_window import JukeboxWindow
        def done(changed):
            self.project_changed()
            self.refresh()
            self.status.set("Jukebox updated (caelum_music.txt). Save the project and build the modpack; online it works when the "
                            "server provides the modpack. Undo reverts it.")
        try:
            return JukeboxWindow(self.root, self.report, self.project, on_done=done)
        except Exception as error:
            messagebox.showerror("Edit Jukebox", str(error))

    def edit_com_decks(self):
        if self.project is None or self.scanning:
            messagebox.showinfo("Edit COM Decks", "Open or create a project first: the COM decks are part of a project.")
            return
        from .com_deck_window import ComDeckWindow
        def done(changed):
            self.project_changed()
            self.refresh()
            self.status.set("COM decks updated (caelum_com_decks.txt). Save the project and build the modpack; Caelum uses it "
                            "once its COM deck support is installed (online: when the server provides the modpack). Undo reverts it.")
        try:
            return ComDeckWindow(self.root, self.report, self.project, on_done=done)
        except Exception as error:
            messagebox.showerror("Edit COM Decks", str(error))

    def edit_sc_weapons(self):
        if self.project is None or self.scanning:
            messagebox.showinfo("Story Character Weapons", "Open or create a project first: the Story Character weapons are part of a project.")
            return
        from .sc_weapon_window import ScWeaponWindow
        def done(changed):
            self.project_changed()
            self.refresh()
            self.status.set("Story Character weapons updated (caelum_sc_weapons.txt). Save the project and build the modpack; "
                            "Caelum uses it (online: when the server provides the modpack). Undo reverts it.")
        try:
            return ScWeaponWindow(self.root, self.report, self.project, on_done=done)
        except Exception as error:
            messagebox.showerror("Story Character Weapons", str(error))

    def new_music(self):
        if self.project is None or self.scanning:
            messagebox.showinfo("New Music", "Open or create a project first: new music is part of a project.")
            return
        from .music_wizard import MusicWizard
        def done(result):
            self.project_changed()
            self.refresh()
            if result:
                number, asset_id, note = result
                if self.category() == "Audio" and self.tree.exists(str(asset_id)):
                    self.tree.selection_set(str(asset_id));self.tree.see(str(asset_id));self.selection()
                self.status.set(f"Added new music {number} (Music > Tracks)" + (f" ({note})" if note else "") +
                                ". Choose it for a story city or a battle stage with Choose Track…; Undo removes it.")
        try:
            return MusicWizard(self.root, self.report, self.project, on_done=done)
        except Exception as error:
            messagebox.showerror("New Music", str(error))

    def new_character(self):
        if self.project is None or self.scanning:
            messagebox.showinfo("New Character", "Open or create a project first: a new character is part of a project.")
            return
        from .character_wizard import CharacterWizard
        def done(asset_id):
            self.project_changed()
            self.refresh()
            if asset_id is not None and self.tree.exists(str(asset_id)):
                self.tree.selection_set(str(asset_id));self.tree.see(str(asset_id));self.selection()
                self.status.set(f"New character {self.report['assets'][asset_id]['name']} (Characters > Custom Characters). "
                                "Save the project and build the modpack; Undo removes it.")
        try:
            return CharacterWizard(self.root, self.report, self.project, characters=self.characters, on_done=done)
        except Exception as error:
            messagebox.showerror("New Character", str(error))

    def new_npc(self):
        if self.project is None or self.scanning or self.characters is None:
            messagebox.showinfo("New NPC", "Open or create a project first, and let the NPCs tab finish building its list: "
                                "a new NPC is part of a project.")
            return
        from .npc_wizard import NpcWizard
        from . import npc_pool
        def done(plan):
            npc_pool.publish_names(self.project, self.characters)
            self.project_changed()
            self.refresh()
            entry = next(s["entry"] for s in npc_pool.slots(self.characters) if s["type"] == plan["slot"])
            if self.tree.exists(f"fld{entry}"):
                self.tree.selection_set(f"fld{entry}");self.tree.see(f"fld{entry}");self.selection()
            self.status.set(f"Added the new NPC \"{plan['name']}\" (slot {plan['label']}). Save the project and build the "
                            "modpack to see it in game; Undo removes it.")
        try:
            return NpcWizard(self.root, self.report, self.project, self.characters, on_done=done, show_source=self.open_npc)
        except Exception as error:
            messagebox.showerror("New NPC", str(error))

    def batch_export(self, kind):
        """Files > Batch Export: choose a folder, then export every card picture, music track or texture into it
        (batch_export.BatchWindow: progress bar, Cancel, then the count of exported files and OK). One at a time."""
        from . import batch_export
        if not self.report or self.scanning:
            messagebox.showinfo(batch_export.TITLES[kind], "Open a disc first (and let indexing finish).")
            return None
        if not game_profiles.batch_enabled(self.report, batch_export.TITLES[kind]):
            messagebox.showinfo(batch_export.TITLES[kind], "This export needs an Episode III disc.")
            return None
        if self.batch_window is not None and self.batch_window.window.winfo_exists():
            self.batch_window.window.lift()
            return self.batch_window
        folder = filedialog.askdirectory(title=f"{batch_export.TITLES[kind]}: choose a folder", mustexist=False)
        if not folder:
            return None
        def closed(result):
            self.batch_window = None
            if result and "written" in result:
                self.status.set(f"Exported {result['written']} files to {folder}")
        self.batch_window = batch_export.BatchWindow(self.root, kind, self.report, self.project, folder, on_close=closed)
        return self.batch_window

    def view_flags(self, flag=None):
        from .quest_flags_window import FlagsWindow
        try:
            return FlagsWindow(self.root, self.report, self.project, open_script=lambda asset_id, label: self.view_script(label, asset_id),
                               on_change=self.project_changed, select=flag)
        except Exception as error:
            messagebox.showerror("Flags", str(error))

    def edit_episode_text(self):
        if not self.project or self.selected is None:
            return
        asset_id = self.selected
        def action():
            from .episode_text_window import EpisodeTextWindow
            EpisodeTextWindow(self.root, self.project, asset_id, lambda: (self.project_changed(), self.refresh()))
        self.project_action(action, refresh=False)

    def edit_placements(self):
        from . import quest_sets, quest_dat
        asset = self.report["assets"][self.selected] if self.selected is not None else None
        if not self.project or asset is None or not (quest_sets.is_set(asset) or quest_dat.is_quest_dat(asset)):
            return
        from .quest_editor import PlacementEditor
        asset_id = self.selected
        self.project_action(lambda: PlacementEditor(self.root, self.project, asset_id, lambda: (self.project_changed(), self.refresh()),
                                                    show_script=lambda script, label: self.view_script(label, script),
                                                    open_npc=self.open_npc, open_prop=self.go_to_prop), refresh=False)

    def export_placements(self):
        from . import quest_sets, quest_dat
        asset = self.report["assets"][self.selected] if self.selected is not None else None
        if asset is None or not (quest_sets.is_set(asset) or quest_dat.is_quest_dat(asset)):
            return
        stem = asset["name"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        from . import placements_dialog
        section = None
        if quest_dat.is_quest_dat(asset):   # one floor's objects or enemies per GLB (each floor has its own scene)
            from .scene_import import Reader
            try:
                rows = quest_dat.editable_sections(Reader(self.report, self.project).read(asset["id"]))
            except Exception as error:
                messagebox.showerror("Export Placements GLB", str(error));return
            picked = placements_dialog.ask(self.root, getattr(self, "placements_display", "Arrows Only"), [(r[0], r[4]) for r in rows])
            if picked is None:
                return
            choice, section = picked
            row = next(r for r in rows if r[0] == section)
            stem += f"_s{section:02d}_{'objects' if row[1] == 1 else 'enemies'}_floor{row[2]}"
        else:
            choice = placements_dialog.ask(self.root, getattr(self, "placements_display", "Arrows Only"))
        if choice is None:
            return
        self.placements_display = choice;meshes = choice == "Meshes + Textures"
        path = filedialog.asksaveasfilename(title="Export placements for Blender", defaultextension=".glb", initialfile=stem + "_placements.glb",
                                            filetypes=[("glTF binary", "*.glb")])
        if not path:
            return
        report, project, events, generation = self.report, self.project, self.events, self.generation
        self.status.set(f"Exporting the placements of {asset['name']}…")
        def work():
            try:
                from . import scene_parts
                glb, info = quest_sets.export_glb(report, asset, project, meshes=meshes, section=section)
                scene_parts.atomic_bytes(path, glb)
                events.put(("placements_export", generation, (path, info)))
            except Exception as error:
                events.put(("placements_error", generation, ("Export Placements GLB", str(error))))
        self.preview_pool.submit(work)

    def import_placements(self):
        from . import quest_sets, scene_import, quest_dat
        asset = self.report["assets"][self.selected] if self.selected is not None else None
        if self.project is None or asset is None or not (quest_sets.is_set(asset) or quest_dat.is_quest_dat(asset)):
            return
        path = filedialog.askopenfilename(title="Edited placements GLB (from Export: Placements GLB…)", filetypes=[("Binary glTF", "*.glb")])
        if not path:
            return
        report, asset_id, project, events, generation = self.report, self.selected, self.project, self.events, self.generation
        reader = scene_import.Reader(report, project)
        self.status.set("Comparing the placements with the game data…")
        def work():
            try:
                with Path(path).open("rb") as stream:
                    data = stream.read(scene_import.MAX_FILE + 1)
                if len(data) > scene_import.MAX_FILE:
                    raise ValueError("GLB exceeds 128 MiB")
                new, lines, notes = quest_sets.plan_glb(report, asset_id, data, reader)
                events.put(("placements_import", generation, (project, report, asset_id, new, lines, notes)))
            except Exception as error:
                events.put(("placements_error", generation, ("Import Placements GLB", str(error))))
        self.preview_pool.submit(work)

    def confirm_placements(self, asset_id, new, lines, notes):
        from . import quest_sets
        name = self.report["assets"][asset_id]["name"]
        if not lines:
            self.status.set(f"{name}: nothing changed")
            if notes:   # e.g. the file's changes are already in the project
                messagebox.showinfo("Import Placements GLB", "\n".join(notes[:10]))
            return
        text = [f"Import into {name}:", ""] + ["• " + line for line in lines]
        if notes:
            text += ["", "Notes:"] + ["• " + n for n in notes[:10]]
        text += ["", "This is one Undo step. Apply?"]
        if not messagebox.askyesno("Import Placements GLB", "\n".join(text)):
            return
        try:
            quest_sets.apply_placements(self.project, asset_id, new)   # a set, or a quest file with one section rebuilt
            self.project_changed();self.refresh()
            self.status.set(f"Imported placements into {name}: " + "; ".join(lines) + ". Save the project and build the modpack.")
        except Exception as error:
            messagebox.showerror("Import Placements GLB", str(error))

    def edit_shop_text(self):
        if not self.project or self.selected is None:
            return
        def action():
            asset = self.report["assets"][self.selected]
            if not shop_text.kind(asset):
                raise ValueError("Select a TextShop<Language>.rel in Text")
            from .ui_text_editor import ShopTextEditor
            ShopTextEditor(self.root, self.project, asset["id"], lambda: (self.project_changed(), self.refresh()))
        self.project_action(action, refresh=False)

    def edit_fixed_text(self):
        if not self.project or self.selected is None:
            return
        def action():
            asset = self.report["assets"][self.selected]
            if not dice_text.kind(asset):
                raise ValueError("Select a TextDice or TextState file in Text")
            from .ui_text_editor import FixedTextEditor
            FixedTextEditor(self.root, self.project, asset["id"], lambda: (self.project_changed(), self.refresh()))
        self.project_action(action, refresh=False)

    def tree_double_click(self, event):
        """Audio tab: double-clicking a sound effect row (a .samp / .sdir of sound.bin, a Battle announcer line) opens
        it in the Sound Effects window, as Edit Sound Effects… does. Group rows keep Tk's open / close."""
        if self.category() != "Audio" or not self.report:
            return None
        iid = self.tree.identify_row(event.y)
        if not iid or self.tree.get_children(iid):
            return None
        if self.tree.selection() != (iid,):
            self.tree.selection_set(iid);self.selection()
        from . import musyx
        if self.selected is None or not musyx.kind(self.report["assets"][self.selected]):
            return None
        self.edit_sounds()
        return "break"

    def edit_sounds(self):
        from . import musyx
        if not self.project or self.selected is None or not musyx.kind(self.report["assets"][self.selected]):
            messagebox.showinfo("Select sounds", "Open a project and select a sound group's .samp or .sdir in Audio.")
            return
        from .sound_editor import SoundEditor
        asset_id = self.selected
        line = None   # a Battle announcer row: open on its sample
        sel = self.tree.selection()
        if sel and sel[0].startswith("anc") and getattr(self, "announcer_lines", None):
            line = self.announcer_lines[int(sel[0][3:])]["index"]
        search = getattr(self, "sound_search", "") if self.category() == "Audio" else ""   # an Episode I&II hint search
        self.project_action(lambda: SoundEditor(self.root, self.project, asset_id, lambda: (self.project_changed(), self.refresh()),
                                                select=line, search=search), refresh=False)

    def show_loop(self):
        asset = self.report["assets"][self.selected] if self.selected is not None else None
        if not self.project or asset is None or not adx.is_asset(asset):
            return
        try:
            start, end, length, rate = self.project.audio_loop(asset["id"])
        except Exception as error:
            self.loop_text.set("")
            self.loop_info.set(str(error))
            return
        self.loop_text.set("" if start is None else adx.format_time(start, rate))
        self.loop_info.set(f"Length {adx.format_time(length, rate)}" + ("" if start is None else f" · loops back from {adx.format_time(end, rate)}"))

    def apply_loop(self):
        asset_id = self.audio_selection()
        if asset_id is None:
            return
        def action():
            self.project.set_audio_loop(asset_id, self.loop_text.get())
            self.status.set("Loop point changed without re-encoding · Undo is available; changes are not saved yet.")
        self.project_action(action)
        self.show_loop()

    def player_tracks(self):
        if not self.report or self.category() != "Audio":
            return []
        return self.audio_player_tracks()

    def player_selected(self):
        if self.report and self.selected is not None and adx.is_asset(self.report["assets"][self.selected]):
            return self.selected
        return None

    def player_select(self, asset_id):
        self.audio_player_select(asset_id)

    def player_version(self, asset_id):
        return self.project.edits.get(str(asset_id)) if self.project else None

    def player_load(self, asset_id, token):
        """Decode off the UI thread, reading only: this must not snapshot stock into the project."""
        report, project, version = self.report, self.project, self.player_version(asset_id)
        def work():
            try:
                data = project.object(version) if version else resolve(report, asset_id)
                self.events.put(("player", token, (asset_id, adx.to_wav(data), report["assets"][asset_id]["name"], version)))
            except Exception as error:
                self.events.put(("player_error", token, str(error)))
        self.preview_pool.submit(work)

    def audio_selection(self):
        from . import adx
        if not self.project or self.selected is None or not adx.is_asset(self.report["assets"][self.selected]):
            messagebox.showinfo("Select audio", "Open a project and select a standalone .adx stream in Audio.")
            return None
        return self.selected

    def export_wav(self):
        asset_id = self.audio_selection()
        if asset_id is None:
            return
        asset = self.report["assets"][asset_id]
        # an area-music track (unnamed AFS member): slbgm_forest_07.wav
        name = (f"{asset['locator'][0]['path'].rsplit('.', 1)[0]}_{asset['locator'][1].get('ordinal', 0):02d}" if adx.is_area_track(asset)
                else asset["name"].rsplit(".", 1)[0]) + ".wav"
        path = filedialog.asksaveasfilename(defaultextension=".wav", initialfile=name, filetypes=[("WAV", "*.wav")])
        if path:
            def action():
                Path(path).write_bytes(self.project.export_audio(asset_id))
                self.status.set(f"Exported {Path(path).name}")
            self.project_action(action, refresh=False)

    def import_wav(self):
        asset_id = self.audio_selection()
        if asset_id is None:
            return
        path = filedialog.askopenfilename(filetypes=[("WAV", "*.wav")])
        if path:
            def action():
                changed = self.project.import_audio(asset_id, Path(path).read_bytes())
                note = f" ({self.project.import_note})" if self.project.import_note else ""
                self.status.set(f"Imported WAV as lossy ADX{note} · Undo is available; changes are not saved yet." if changed
                                else "WAV matches the current stream; nothing changed.")
            self.project_action(action)

    def edit_ai(self):
        if not self.project or self.selected is None:
            messagebox.showinfo("Select AI parameters", "Open a project and select aiprm.dat in Battles or Parameters.")
            return
        def action():
            asset=self.report["assets"][self.selected]
            if not is_ai_asset(asset):raise ValueError("Select aiprm.dat in Battles or Parameters")
            from .ai_editor import AIEditor
            AIEditor(self.root,self.project,asset["id"],lambda:(self.project_changed(),self.refresh()))
        self.project_action(action,refresh=False)

    def edit_particles(self):
        if not self.project or self.selected is None:
            messagebox.showinfo("Select a particle table", "Open a project and select particleentry.dat or a particleentry*.dat in Parameters.")
            return
        def action():
            asset = self.report["assets"][self.selected]
            if not particle_tables.is_asset(asset):raise ValueError("Select particleentry.dat or a particleentry*.dat in Parameters")
            from .particle_editor import ParticleEditor
            ParticleEditor(self.root, self.project, asset["id"], lambda: (self.project_changed(), self.refresh()))
        self.project_action(action, refresh=False)

    def edit_map(self):
        if not self.project or self.selected is None:
            messagebox.showinfo("Select map", "Open a project and select a battle map or mapinf language index in Battles.")
            return
        def action():
            from .battle_maps import kind
            if not kind(self.report["assets"][self.selected]) and self.project.download_map(self.selected) is None:
                raise ValueError("Select a CardBattleMap map or language index, or a download quest")
            from .map_editor import MapEditor
            MapEditor(self.root,self.project,self.selected,lambda:(self.project_changed(),self.refresh()))
        self.project_action(action,refresh=False)


def launch(disc=None, report=None, project=None):
    console_log.install()   # File > Console Log…: warnings, errors and tracebacks are kept from the start
    from . import i18n
    i18n.install()   # text reaching Tk is shown in the interface language (Language menu)
    i18n.set_language(i18n.startup_language())
    root = tk.Tk()
    app = Modkit(root, disc, report)
    app.status.trace_add("write", lambda *_: console_log.info("Status: %s", app.status.get()))
    app.remember_disc = True
    from . import game_dir
    app.status.set(game_dir.describe())
    if game_dir.error():   # a -gamedir that does not hold Caelum: say so, the rest of the Modkit works
        root.after(300, lambda: messagebox.showwarning("Caelum folder", game_dir.error() + ". Test in Caelum needs Caelum's folder."))
    if not (disc or report or project):
        # Reopen the last opened project (it brings its own disc); without one, rescan the last disc.
        project = next((p for p in read_recent_projects() if (Path(p) / "project.caelum-modkit.json").is_file()), None)
        last = read_last_disc() if project is None else None
        if last:
            app.quiet_scan = True
            app.start_scan(last)
    if project:
        app.open_project_folder(project)
    app.start_mcp()   # the MCP server, when File > MCP Settings… has it turned on
    root.mainloop()
