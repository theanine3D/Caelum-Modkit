"""Music in the Audio tab: which track each scene plays, what can be changed without the executable, new tracks.

Ground truth is the game code as researched in pso_ep3_music_assignment.md (port functions cited there):

* every background track is started by file name: PSO3_BGM_PlayFile 0x8013125C (port sys/sound.c), or
  PSO3_BGM_PlayIfDifferent 0x8014A354;
* most names come from pointer tables in PsoV3.dol. They are found here by their content (the first names of each
  table), so the same code reads the PAL, USA and Japan executables: stage music (TCGame_GetStageBgmFile 0x80229F7C,
  PAL 0x80479E60), story city (Battle_GetStageBgmFile 0x802CB5D0, PAL 0x804811A8), lobby (Lobby_PlaySeasonalBgm
  0x800B7438), jukebox (JukeBox_PlayTrack 0x8030DCF4), sound test (TWindowOptionCtrl_PlayJukeboxTrack 0x801716E4);
* data on the disc picks three of them: the story city track is quest opcode set_bgm (0xEB, PSO3_QOp_EB_set_bgm
  0x80106818) in label 0 of each chapter's city script, an index into the 10-name story table; a character episode
  (kranz/silfer/inolis/lura/endu/breakNN_{E,J,f,g,s}.bin) names its tracks itself: op 07 carries a 16-byte name and
  PSO3_EvOp_PlayBGM 0x80292EB8 plays "%s.adx";
* Caelum's file lookup asks the modpacks before the disc (runtime/host.c host_fst_find_exact, by file name), so a pack
  can add a stream the disc does not have: a new track for an episode, or a name the executable asks for that the
  disc lacks ("free slots": open.adx is lobby event 6).

With Caelum, the project's music list (music_list.py: caelum_music.txt, runtime/music_ext.h) also gives the story city
new music numbers 10.. (set_bgm), battle stages their own track, and the jukebox a price and more songs.

Everything else is fixed in the executable; those rows say so and offer Import WAV on the stream instead.
"""
from __future__ import annotations

import json
import re
import struct
from functools import lru_cache
from pathlib import Path, PurePosixPath

from .formats import FormatError

EPISODE_NAME = re.compile(r"scenario/(kranz|silfer|inolis|lura|endu|break)(\d+)_([ejfgs])\.bin")
CITY_SCRIPT = re.compile(r"scenario/snr_(hero|dark)_(\d+)/map_city_scenario_[hd]_(\d+)(_[efgjs])?\.bin")
TRACK_STEM = re.compile(r"[A-Za-z0-9_]{1,15}")   # an episode's name field is 16 bytes with its NUL
NEW_TRACK_NAME = re.compile(r"[A-Za-z0-9_]{1,40}\.adx")
EPISODE_FIELD = 16
SET_BGM = 0xEB
EPISODE_LANGUAGES = ("E", "J", "f", "g", "s")
# Episode command lengths (EventScript_Step 0x80293468; op 0 carries a parameter in its length field).
GROUPS = ("Music", "Free slots", "Area music", "Jingles", "Sound effects", "Movies and unused", "Other audio")
SCENE_GROUPS = ("Battle stages", "Story city", "Character episodes", "Lobby and events", "Menus and screens",
                "Jukebox", "Sound test")

# Tables of PsoV3.dol, found by their first names (all three regions hold the same names).
TABLES = {
    "stage": (("hone.adx", "kouzan1.adx", "mori2_1.adx"), 19, "PSO3_TCGame_GetStageBgmFile 0x80229F7C"),
    "story": (("kenkyu_c.adx", "event_co.adx", "event_de.adx"), 10, "PSO3_Battle_GetStageBgmFile 0x802CB5D0"),
    "lobby": (("kenkyu_c.adx", "lobby.adx", "lobby_b.adx"), 3, "PSO3_Lobby_PlaySeasonalBgm 0x800B7438"),
    "jukebox": (("mainthem.adx", "select.adx", "option1.adx", "option2.adx"), 52, "PSO3_JukeBox_PlayTrack 0x8030DCF4"),
    "soundtest": (("mainthem.adx", "opening.adx", "logo_1.adx", "title.adx"), 49, "PSO3_TWindowOptionCtrl_PlayJukeboxTrack 0x801716E4"),
}
# Lobby event number (DA packet, r13-0x598C) -> cue, from the jump table 0x8044DEA0 of Lobby_PlaySeasonalBgm.
LOBBY_EVENTS = ((1, "jinglebell.adx"), (3, "valentin.adx"), (4, "easter.adx"), (5, "halloween.adx"), (6, "open.adx"),
                (7, "shogatsu.adx"), (9, "valentin.adx"), (10, "wedding.adx"), (12, "live.adx"), (14, "live.adx"))
EVENT_NAMES = {1: "Christmas", 3: "Valentine's Day", 4: "Easter", 5: "Halloween", 6: "event 6", 7: "New Year",
               9: "White Day", 10: "Wedding", 12: "event 12 (Spring)", 14: "event 14"}
# Single names in code: (key, title, file, where).
SCREENS = (
    ("logo", "Logo", "logo_2.adx", "PSO3_TLogo_Ctor 0x8009DC54"),
    ("title", "Title screen", "title.adx", "PSO3_Title_Setup 0x801BB610, PSO3_Scene18_Title_Enter 0x801BEF78"),
    ("menu.option", "Option scene", "option1.adx", "PSO3_Session_CreateModeObject 0x8014A7F4 (session mode 3)"),
    ("menu.select", "Menus (deck select, story select, ...)", "select.adx", "PSO3_Session_CreateModeObject 0x8014A7F4"),
    ("menu.soundtest_exit", "Sound test, leaving without playing", "advr.adx", "PSO3_TWindowOptionCtrl_Update 0x80171FD8"),
    ("chara", "Character creation", "CHARA.adx", "PSO3_CharaCreate_SceneSetup (call 0x80187450)"),
    ("tutorial", "Tutorial", "tutrial.adx", "PSO3_TCardTutorialMain_Ctor (call 0x802BFE5C)"),
    ("deck_edit", "Deck editor", "option2.adx", "PSO3_CharCtl_BindBones 0x8027D864 (.sdata pointer r13-0x6B80)"),
    ("watch", "Spectator waiting room", "kenkyu_c.adx", "PSO3_CardMode19_WatchPre_Start (call 0x802CC82C)"),
    ("card_select", "Card-select mode (TCard00)", "duel2.adx", "PSO3_TCard00_Select_ModeStart (call 0x8023154C)"),
    ("win", "Battle won (fanfare)", "q_win.adx", "PSO3_TCAeLayWinLose_Update 0x8021602C"),
    ("lose", "Battle lost (fanfare)", "q_lose.adx", "PSO3_TCAeLayWinLose_Update 0x8021602C"),
    ("results", "Battle results", "resalt.adx", "PSO3_CardMode16_Result_Start 0x80296E78"),
    ("game_over", "Game over", "q_lose.adx", "PSO3_TCardGameOver_Ctor (call 0x802BF7C8)"),
    ("quest.clear", "Story sting: clear (quest bgm 0)", "clear.adx", "PSO3_QOp_55_bgm 0x80108ED4"),
    ("quest.miniclear", "Story sting: mini clear (quest bgm 1)", "miniclear.adx", "PSO3_QOp_55_bgm 0x80108ED4"),
    ("ending_text", "End text screen", "ending.adx", "PSO3_TItemReverseTech_Ctor (call 0x80075370; reach not traced)"),
)
# Names the executable asks for that a disc may lack, with where they would play. Unreached ones are not offered.
SLOTS = (
    ("open.adx", "Lobby music during lobby event 6 (and sound test entry 41)", True),
    ("advr.adx", "Options sound test: the music after leaving without playing a track", True),
    ("opening.adx", "Options sound test entry 2", True),
    ("minicler.adx", "Options sound test entry 45", True),
    ("ending.adx", "End text screen (TAdEndText); whether play reaches it was not traced", None),
    ("Event.adx", "Music item (TBgmControllerSpawner, item byte 1); which item carries it was not traced", None),
    ("ED_PIANO.adx", "Music item (TBgmControllerSpawner, item byte 6); which item carries it was not traced", None),
)
FIXED_REASON = ("This name is fixed in the game's executable (PsoV3.dol), which a modpack cannot change. Import WAV… on "
                "the stream changes it here and in every other scene that uses the same file.")


@lru_cache(None)
def stage_names():
    names = {}
    def walk(o):
        if isinstance(o, dict):
            if "stage" in o and "stage_name" in o:
                names.setdefault(o["stage"], o["stage_name"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(json.loads(Path(__file__).with_name("props.json").read_text(encoding="utf-8")))
    return names


# ---- PsoV3.dol ----

class Dol:
    """The executable's sections, for reading its data tables by address."""

    def __init__(self, data):
        if len(data) < 0x100:
            raise FormatError("PsoV3.dol is too small")
        offsets, addresses, sizes = (struct.unpack_from(">18I", data, o) for o in (0, 0x48, 0x90))
        self.data, self.sections = data, [(o, a, s) for o, a, s in zip(offsets, addresses, sizes) if s and o + s <= len(data)]

    def offset(self, address):
        for o, a, s in self.sections:
            if a <= address < a + s:
                return o + address - a
        return None

    def u32(self, address):
        o = self.offset(address)
        return None if o is None or o + 4 > len(self.data) else struct.unpack_from(">I", self.data, o)[0]

    def cstr(self, address):
        o = self.offset(address)
        if o is None:
            return None
        end = self.data.find(b"\0", o, o + 64)
        return None if end < 0 else self.data[o:end].decode("latin-1")

    def string_addresses(self, text):
        out, needle, at = [], text.encode("latin-1") + b"\0", 0
        while True:
            at = self.data.find(needle, at)
            if at < 0:
                return out
            if at == 0 or self.data[at - 1] == 0 or at % 4 == 0:   # a whole string (word-aligned ones may follow data)
                for o, a, s in self.sections:
                    if o <= at < o + s:
                        out.append(a + at - o)
            at += 1

    def has_string(self, text):
        return bool(self.string_addresses(text))

    def find_table(self, names, count):
        """(address, [names]) of the pointer table whose first entries point at these names, or (None, None)."""
        firsts = set(self.string_addresses(names[0]))
        if not firsts:
            return None, None
        limit = len(self.data) - 4 * len(names)
        hits = set()   # word-aligned offsets holding a pointer to the first name (bytes.find: no per-word unpacking)
        for first in firsts:
            needle, at = struct.pack(">I", first), 0
            while (at := self.data.find(needle, at)) >= 0:
                if at % 4 == 0 and at <= limit:
                    hits.add(at)
                at += 1
        for at in sorted(hits):
            address = next((a + at - o for o, a, s in self.sections if o <= at < o + s), None)
            if address is None:
                continue
            entries = [self.cstr(self.u32(address + 4 * i) or 0) for i in range(count)]
            if entries[:len(names)] == list(names) and all(entries):
                return address, entries
        return None, None


def dol_of(report, project=None):
    asset = next((a for a in report["assets"] if a["depth"] == 0 and a["name"].lower() == "psov3.dol"), None)
    if asset is None:
        raise FormatError("PsoV3.dol is not in this disc's catalog")
    from .catalog import resolve
    return Dol(resolve(report, asset["id"]))


# ---- reading files as the project has them ----

def current_bytes(report, project, asset_id):
    if project is not None and str(asset_id) in project.edits:
        return project.object(project.edits[str(asset_id)])
    if report["assets"][asset_id]["locator"][0].get("new"):
        return b""
    from .catalog import resolve
    return resolve(report, asset_id)


def stock_bytes(report, project, asset_id):
    if project is not None and str(asset_id) in project.state["stock"]:
        return project.object(project.state["stock"][str(asset_id)])
    if report["assets"][asset_id]["locator"][0].get("new"):
        return b""
    from .catalog import resolve
    return resolve(report, asset_id)


# ---- character episodes ----

def is_episode(asset):
    return asset.get("depth", 1) == 0 and bool(EPISODE_NAME.fullmatch(asset["name"].lower()))


def episode_commands(data):
    """[(offset, op, payload offset, length)] of an episode's command stream, which must end at the file's end."""
    if len(data) < 0x30:
        raise FormatError("Episode script too small")
    count = struct.unpack_from(">I", data, 4)[0]
    base = 0x30 + 4 * count
    if count > 4096 or base > len(data):
        raise FormatError("Episode script message table out of bounds")
    end = base
    for i in range(count):
        start = base + struct.unpack_from(">I", data, 0x30 + 4 * i)[0]
        stop = data.find(b"\0", start)
        if start >= len(data) or stop < 0:
            raise FormatError("Episode message out of bounds")
        end = max(end, stop + 1)
    at = ((end + 3) & ~3) + 4   # zero padding, then one u32 (0x22 / 0x2A), then the commands
    out = []
    while at + 4 <= len(data):
        op, _, length = struct.unpack_from(">BBH", data, at)
        if op == 0:
            length = 0
        out.append((at, op, at + 4, length))
        at += 4 + length
        if op == 0x10:
            break
    if at != len(data) or not out or out[-1][1] != 0x10:
        raise FormatError("Episode command stream does not end at the end of the file")
    return out


def episode_tracks(data):
    """[(payload offset, track file name)] of the episode's op 07 commands, in order."""
    out = []
    for at, op, payload, length in episode_commands(data):
        if op == 7:
            if length != EPISODE_FIELD:
                raise FormatError("Episode music command has an unexpected length")
            out.append((payload, data[payload:payload + EPISODE_FIELD].split(b"\0")[0].decode("latin-1") + ".adx"))
    return out


def validate_episode(data, name="episode"):
    episode_commands(data)
    return data


def set_episode_track(data, index, file_name):
    stem = file_name[:-4] if file_name.lower().endswith(".adx") else file_name
    if not TRACK_STEM.fullmatch(stem):
        raise FormatError("An episode can play a track whose name (without .adx) is 1 to 15 letters, digits or _")
    tracks = episode_tracks(data)
    if not 0 <= index < len(tracks):
        raise FormatError("This episode has no such music cue")
    at = tracks[index][0]
    return data[:at] + stem.encode("ascii").ljust(EPISODE_FIELD, b"\0") + data[at + EPISODE_FIELD:]


def episodes(report, project=None):
    """{episode stem: {language letter: asset id}} for the disc's episode scripts."""
    out = {}
    for a in report["assets"][:report["assets_count"]]:
        m = EPISODE_NAME.fullmatch(a["name"].lower()) if a["depth"] == 0 else None
        if m:
            out.setdefault(m.group(1) + m.group(2), {})[a["name"][-5]] = a["id"]
    return out


# ---- story city (set_bgm) ----

def chapters(report, project=None):
    """{(side, number): [city script asset ids, all languages]}, the disc's and the project's added chapters."""
    out = {}
    for a in report["assets"]:
        if a["depth"] or a.get("kind") != "Quest bytecode":
            continue
        if a["locator"][0].get("new") and not (project and project.new_file_present(a["id"])):
            continue
        m = CITY_SCRIPT.fullmatch(a["name"].lower())
        if m:
            out.setdefault((m.group(1), int(m.group(3))), []).append(a["id"])
    return out


def story_site(data, name="script.bin"):
    """(offset of the 4-byte value, value) of the set_bgm in label 0 (the chapter's start), or None."""
    from . import quest_script as qsc
    script = qsc.Script(data, name)
    start = script.labels[0] if script.labels else 0xFFFFFFFF
    if start == 0xFFFFFFFF:
        return None
    previous = None
    for ins in script.instructions:
        if ins.pc < start:
            continue
        if ins.pc != start and ins.pc in script.by_offset:
            return None   # the next label: label 0 sets no story track
        if ins.op == SET_BGM:
            if previous is None or previous.name != "arg_pushl" or previous.args[0][0] != "w":
                return None
            return script.code_off + previous.pc + 1, previous.args[0][1]
        previous = ins
    return None


def set_story_value(data, value, name="script.bin", extra=()):
    """extra: the new music numbers (10..) the project's music list gives (Caelum plays them)."""
    site = story_site(data, name)
    if site is None:
        raise FormatError("This chapter's script sets no story track at its start")
    if not 0 <= value <= 9 and value not in extra:
        raise FormatError("The story track is one of the ten story names (0 to 9) or a new music number of this project")
    return data[:site[0]] + struct.pack("<I", value) + data[site[0] + 4:]


# ---- catalog ----

def catalog(report, project=None):
    """Scenes (rows of the By scene group), tracks and free slots for the Audio tab."""
    assets = report["assets"]
    dol = dol_of(report, project)
    tables, missing_tables = {}, []
    for key, (names, count, where) in TABLES.items():
        address, entries = dol.find_table(names, count)
        if entries is None:
            missing_tables.append(key)
        tables[key] = (address, entries or [], where)
    tracks = {}
    for a in assets:
        if a["depth"] or a.get("kind") != "ADX stream" or not a["name"].lower().endswith(".adx"):
            continue
        if a["locator"][0].get("new") and not (project and project.new_file_present(a["id"])):
            continue
        tracks[PurePosixPath(a["name"]).name.lower()] = a["id"]
    from . import music_list
    listed = music_list.load(project)
    scenes = []

    def add(group, key, title, file, source, where, remap=None, **extra):
        scenes.append(dict(group=group, key=key, title=title, file=file, source=source, where=where, remap=remap,
                           track=tracks.get(file.lower()), **extra))

    address, entries, where = tables["stage"]
    for stage, file in enumerate(entries):
        own = listed["stages"].get(stage)
        add("Battle stages", f"stage.{stage}", f"Stage {stage:#04x}: {stage_names().get(stage, 'stage')}", own or file,
            "music list" if own else "executable",
            (f"{where}, table {address:#010x}" if address else where) + "; Caelum: stage line of caelum_music.txt", "stage",
            stage=stage, stock_file=file)
    story = tables["story"][1]
    add("Story city", "city.free", "City outside story mode", "kenkyu_c.adx", "executable",
        "PSO3_Battle_GetStageBgmFile 0x802CB5D0 (not story mode)")
    for (side, number), ids in sorted(chapters(report, project).items()):
        value, sites = None, []
        for asset_id in sorted(ids, key=lambda i: assets[i]["name"]):
            data = current_bytes(report, project, asset_id)
            site = story_site(data, assets[asset_id]["name"]) if data else None
            if site:
                sites.append(asset_id)
                value = site[1] if value is None else value
        if value is None:
            continue
        file = (story[value] if story and 0 <= value < len(story) else listed["music"][value][0] if value in listed["music"]
                else story[0] if story else "kenkyu_c.adx")
        add("Story city", f"story.{side}.{number}", f"{'Hunters' if side == 'hero' else 'Arkz'} chapter {number}", file, "quest script",
            "quest opcode set_bgm (0xEB) in label 0 of the chapter's city script; PSO3_QOp_EB_set_bgm 0x80106818", "story",
            value=value, files=sites)
    for stem, languages in sorted(episodes(report, project).items()):
        reference = languages.get("E") or next(iter(languages.values()))
        try:
            cues = episode_tracks(current_bytes(report, project, reference))
        except FormatError:
            continue
        for index, (_, file) in enumerate(cues):
            add("Character episodes", f"episode.{stem}.{index}", f"{stem} · cue {index + 1} of {len(cues)}", file, "episode script",
                "episode op 07 -> PSO3_EvOp_PlayBGM 0x80292EB8 (\"%s.adx\")", "episode", index=index,
                files=[languages[k] for k in EPISODE_LANGUAGES if k in languages])
    lobby = tables["lobby"][1]
    add("Lobby and events", "lobby.base", "Lobby (lobby numbers 0-14)", lobby[1] if len(lobby) > 1 else "lobby.adx", "executable",
        "PSO3_Lobby_PlaySeasonalBgm 0x800B7438")
    add("Lobby and events", "lobby.high", "Lobby (lobby numbers 15 and up)", lobby[2] if len(lobby) > 2 else "lobby_b.adx", "executable",
        "PSO3_Lobby_PlaySeasonalBgm 0x800B7438")
    for event, file in LOBBY_EVENTS:
        add("Lobby and events", f"lobby.event.{event}", f"Lobby event {event} ({EVENT_NAMES.get(event, 'event')})", file, "executable",
            "PSO3_Lobby_PlaySeasonalBgm 0x800B7438 (server event number, jump table 0x8044DEA0)")
    add("Lobby and events", "auction", "Card auction", "lobby_v.adx", "executable", "PSO3_TCCAuctionAct_State0_CreateDisplay (call 0x802EE53C)")
    for key, title, file, where in SCREENS:
        add("Menus and screens", key, title, file, "executable", where)
    for index, file in enumerate(tables["jukebox"][1]):
        add("Jukebox", f"jukebox.{index}", f"Lobby jukebox song {index + 1}", file, "executable",
            "PSO3_JukeBox_PlayTrack 0x8030DCF4 (subcommand 6xBF; unlocked by flag bit)")
    for k, (file, label) in enumerate(listed["jukebox"]):
        add("Jukebox", f"jukebox.{len(tables['jukebox'][1]) + k}", f"Lobby jukebox song {music_list.STOCK_SONGS + 1 + k} (added): "
            f"{music_list.song_label(listed, file, label)}", file, "music list",
            "caelum_music.txt jukebox line (Caelum; Edit Jukebox…)", "jukebox", index=k)
    for index, file in enumerate(tables["soundtest"][1]):
        add("Sound test", f"soundtest.{index}", f"Sound test entry {index + 1}", file, "executable",
            "PSO3_TWindowOptionCtrl_PlayJukeboxTrack 0x801716E4 (unlocked by option flag)")
    used = {}
    for scene in scenes:
        used.setdefault(scene["file"].lower(), []).append(scene["title"])
    disc_names = {PurePosixPath(a["name"]).name.lower() for a in assets[:report["assets_count"]] if a["depth"] == 0}
    slots = [dict(name=name, where=where, reached=reached, track=tracks.get(name.lower()))
             for name, where, reached in SLOTS if name.lower() not in disc_names and dol.has_string(name)]
    return {"scenes": scenes, "tracks": tracks, "used": used, "slots": slots, "story": story, "music_list": listed,
            "tables": {k: (v[0], v[2]) for k, v in tables.items()}, "missing_tables": missing_tables}


def group_of(report, asset):
    """Top-level Audio subcategory of a catalog row."""
    name = asset["name"].lower()
    kind = asset.get("kind")
    parent = report["assets"][asset["parent"]]["name"].lower() if asset["parent"] is not None else ""
    if asset["depth"] == 0 and kind == "ADX stream" and name.endswith(".adx"):
        return "Music"
    from . import adx
    if adx.is_area_track(asset) or (asset["depth"] == 0 and kind == "AFS archive" and adx.re.fullmatch(r"slbgm_\w+\.afs", name)):
        return "Area music"   # Episode I&II area music banks and their tracks
    if kind == "ACX stream collection":
        from . import adx
        return "Jingles" if name in adx.JINGLES else "Movies and unused"
    if name == "sound.bin" or parent == "sound.bin" or kind in ("MusyX samples", "MusyX sample directory", "MusyX pool", "MusyX project"):
        return "Sound effects"
    if kind == "Sofdec movie" or parent == "space.afs" or name == "space.afs":
        return "Movies and unused"
    return "Other audio"


# ---- edits (one Undo step each) ----

def _change(project, updates):
    """Store {asset id: bytes} as one Undo step; a file equal to its stock loses its edit."""
    edits = dict(project.edits)
    for asset_id, data in updates.items():
        project.editable_asset(asset_id)
        stock = stock_bytes(project.report, project, asset_id)
        if str(asset_id) not in project.state["stock"] and not project.is_new_file(asset_id):
            project.state["stock"][str(asset_id)] = project.store(stock)
        if data == stock:
            edits.pop(str(asset_id), None)
        else:
            edits[str(asset_id)] = project.store(data)
    if edits == project.edits:
        return False
    project.change(edits)
    return True


def set_scene_track(project, scene, file_name, story=None):
    """Point a story-city or episode scene at another track. Returns True when anything changed."""
    report = project.report
    from . import music_list
    if scene["remap"] == "story":
        names = [n.lower() for n in (story or [])]
        listed = music_list.load(project)
        extra = {f.lower(): n for n, (f, _) in sorted(listed["music"].items(), reverse=True)}
        if file_name.lower() in names:
            value = names.index(file_name.lower())
        elif file_name.lower() in extra:
            value = extra[file_name.lower()]
        else:
            raise FormatError("A story chapter's city plays one of the ten story names (" + ", ".join(story or []) +
                              ") or a new music track of this project (New Music…)")
        updates = {}
        for asset_id in scene["files"]:
            name = report["assets"][asset_id]["name"]
            data = current_bytes(report, project, asset_id)
            updated = set_story_value(data, value, name, listed["music"])
            from . import quest_script
            quest_script.validate(updated, name)
            updates[asset_id] = updated
        return _change(project, updates)
    if scene["remap"] == "episode":
        updates = {}
        for asset_id in scene["files"]:
            data = current_bytes(report, project, asset_id)
            updated = set_episode_track(data, scene["index"], file_name)
            validate_episode(updated)
            updates[asset_id] = updated
        return _change(project, updates)
    if scene["remap"] == "stage":
        before = music_list.load(project)["stages"].get(scene["stage"])
        target = None if file_name.lower() == scene["stock_file"].lower() else file_name
        if (before or "").lower() == (target or "").lower():
            return False
        music_list.set_stage_music(project, scene["stage"], target)
        return True
    if scene["remap"] == "jukebox":
        listed = music_list.load(project)
        songs = list(listed["jukebox"])
        if songs[scene["index"]][0].lower() == file_name.lower():
            return False
        songs[scene["index"]] = (file_name, songs[scene["index"]][1])
        music_list.set_jukebox(project, listed["price"], songs)
        return True
    raise FormatError(FIXED_REASON)


def restore_scene(project, scene):
    """Put a scene's own choice back to the disc's value (only that field; other edits of the files stay)."""
    report = project.report
    if scene["remap"] == "story":
        updates = {}
        for asset_id in scene["files"]:
            name = report["assets"][asset_id]["name"]
            stock_site = story_site(stock_bytes(report, project, asset_id), name)
            if stock_site is None:
                continue
            updates[asset_id] = set_story_value(current_bytes(report, project, asset_id), stock_site[1], name)
        return _change(project, updates)
    if scene["remap"] == "episode":
        updates = {}
        for asset_id in scene["files"]:
            stock = episode_tracks(stock_bytes(report, project, asset_id))
            updates[asset_id] = set_episode_track(current_bytes(report, project, asset_id), scene["index"], stock[scene["index"]][1])
        return _change(project, updates)
    if scene["remap"] == "stage":
        from . import music_list
        if scene["stage"] not in music_list.load(project)["stages"]:
            return False
        music_list.set_stage_music(project, scene["stage"], None)
        return True
    if scene["remap"] == "jukebox":
        raise FormatError("An added jukebox song has no original track: remove it in Edit Jukebox…")
    raise FormatError(FIXED_REASON)


def scene_modified(project, scene):
    if project is not None and scene["remap"] == "stage":
        from . import music_list
        return scene["stage"] in music_list.load(project)["stages"]
    if project is not None and scene["remap"] == "jukebox":
        return True   # an added song
    if project is None or scene["remap"] not in ("story", "episode"):
        return False
    report = project.report
    for asset_id in scene["files"]:
        if str(asset_id) not in project.edits:
            continue
        name = report["assets"][asset_id]["name"]
        if scene["remap"] == "story":
            if story_site(current_bytes(report, project, asset_id), name)[1:] != story_site(stock_bytes(report, project, asset_id), name)[1:]:
                return True
        else:
            if episode_tracks(current_bytes(report, project, asset_id))[scene["index"]][1] != \
                    episode_tracks(stock_bytes(report, project, asset_id))[scene["index"]][1]:
                return True
    return False


# ---- new tracks ----

def blank_stream(channels, rate, highpass=500):
    """A minimal standard ADX (version 3, room for loop fields, one silent frame) used as the header template of a
    new track: adx.from_wav encodes into it with its channel count and rate."""
    if channels not in (1, 2) or not 4000 <= rate <= 96000:
        raise FormatError("A new track needs 1 or 2 channels at 4,000 to 96,000 Hz")
    start = 0x34
    header = bytearray(start)
    header[0:2] = b"\x80\x00"
    header[2:4] = (start - 4).to_bytes(2, "big")
    header[4], header[5], header[6], header[7] = 3, 18, 4, channels
    header[8:12] = rate.to_bytes(4, "big")
    header[12:16] = (32).to_bytes(4, "big")
    header[16:18] = highpass.to_bytes(2, "big")
    header[0x12] = 3
    header[start - 6:start] = b"(c)CRI"
    return bytes(header) + bytes(18 * channels) + b"\x80\x01\x00\x0e" + bytes(14)


def new_track_bytes(wav, loop_whole=True):
    """(ADX bytes, note) for a new track: the WAV's own channels (1-2) and rate (4-96 kHz) are kept; other WAVs are
    converted by FFmpeg (adx.conform) to stereo at 48 kHz. Without a loop in the WAV the whole track loops."""
    from . import adx
    note = None
    try:
        parsed = adx.parse_wav(wav)
        ok = parsed["channels"] in (1, 2) and 4000 <= parsed["rate"] <= 96000
    except FormatError:
        parsed, ok = None, False
    if not ok:
        wav, note = adx.conform(wav, 2, 48000)
        parsed = adx.parse_wav(wav)
    if not parsed["samples"]:
        raise FormatError("WAV has no samples")
    if loop_whole and not parsed["loop"]:
        wav = adx.wav_bytes(parsed["pcm"], parsed["channels"], parsed["rate"], (0, parsed["samples"]))
    data = adx.from_wav(blank_stream(parsed["channels"], parsed["rate"]), wav)
    return data, note


def add_track(project, file_name, wav, note=""):
    """Add a new stream to the project (one Undo step). Returns (asset id, conversion note)."""
    if not NEW_TRACK_NAME.fullmatch(file_name):
        raise FormatError("A track name is 1 to 40 letters, digits or _ followed by .adx")
    data, conversion = new_track_bytes(wav)
    (asset_id,) = project.add_files([(file_name, "ADX stream", data)], note=note or "Track added in the Audio tab")
    return asset_id, conversion
