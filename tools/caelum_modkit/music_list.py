"""The project's music list, caelum_music.txt (Audio tab: Edit Jukebox…, New Music…, Choose Track… on stage rows).

How Caelum and the game use it (runtime/music_ext.h, pso_ep3_caelum_jukebox.md; checked in game 2026-11-13):
- The online lobby jukebox (TObjJukeBox) lists 52 songs (PSO3_TObjJukeBox_CreateSongMenu 8030DDD8, labels text group 2
  0x178+i) and charges 100 Meseta, a number in the code: the menu greys the songs out below it and a pick sends it as
  the BA spend amount (PSO3_NetRandSeq_Request 80316180); the server only checks the funds. The chosen row's id goes to
  every client in subcommand 6xBF, and each plays it through PSO3_JukeBox_PlayTrack 8030DCF4 (ids 0..51 only).
- Caelum reads caelum_music.txt from the active modpacks: `price <meseta>` (menu, help text "Only 100 Meseta per song!",
  spend), `jukebox <file> [label]` (songs 53, 54, ... after the 52; a stock client ignores their ids, a client with the
  same pack plays them), `music <number> <file> <label>` (new music numbers 10..73 after the story city's ten: quest
  opcode set_bgm <number> plays them, PSO3_DeckID_SetIfBattleMode2 802CB56C / PSO3_Battle_GetStageBgmFile 802CB5D0),
  `stage <stage> <file>` and `map <map number> <file>` (battle music, PSO3_TCGame_GetStageBgmFile 80229F7C; the map's
  line wins). Labels are UTF-8; the game shows them in Latin-1 (Japanese: Shift-JIS).
- The file is gameplay data for Caelum's online rule (user decision 2026-11-14): online it is read only from a pack
  the server provides for the session, so the server decides the price; a pack the player installed is switched off
  online, as packs that add cards are. Its .adx tracks stay cosmetic.

The project keeps it as an added file (packed as is), and new tracks as added ADX streams at the disc root, whose file
names the game looks up before the disc's. Every change is one Undo step.
"""
import re
from pathlib import PurePosixPath

from .formats import FormatError

SPEC = "caelum_music.txt"
KIND = "Music list"
STOCK_PRICE = 100
PRICE_MAX = 999999
STOCK_SONGS = 52                 # the jukebox's own songs (table 0x8048A074)
MAX_SONGS = 64                   # songs a pack may append (runtime MUSIC_EXT_MAX_SONGS)
FIRST_MUSIC, LAST_MUSIC = 10, 73  # new music numbers (runtime MUSIC_STOCK_STORY + MUSIC_EXT_MAX_TRACKS - 1)
STAGES = 0x14
LABEL_MAX = 40                   # characters; the runtime keeps 63 encoded bytes
FILE_NAME = re.compile(r"[A-Za-z0-9_.-]{1,27}\.(adx|ADX)")      # runtime: up to 31 characters with .adx
NEW_FILE_NAME = re.compile(r"[A-Za-z0-9_]{1,27}\.adx")          # names New Music gives (Project NEW_FILE_NAME)
HEADER = ("# Caelum music list (Caelum Modkit: Audio tab, Edit Jukebox… / New Music…)\n"
          "# price <meseta> | music <number 10-73> <file.adx> <label> | jukebox <file.adx> [label] | stage <id> <file.adx> | "
          "map <map number> <file.adx>\n")


def empty():
    return {"price": None, "music": {}, "jukebox": [], "stages": {}, "maps": {}}


def check_label(label):
    label = (label or "").strip()
    if not label:
        raise FormatError("Give the song a label for the jukebox menu")
    if len(label) > LABEL_MAX:
        raise FormatError(f"A label has at most {LABEL_MAX} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in label) or label.startswith("#") or label.startswith('"'):
        raise FormatError("A label is one line of text (no control characters, no leading # or quote)")
    for encoding in ("latin-1", "shift_jis"):
        try:
            label.encode(encoding)
            return label
        except UnicodeEncodeError:
            pass
    raise FormatError("The game's font shows Latin letters (with accents) or Japanese; this label has other characters")


def check_file(name):
    if not FILE_NAME.fullmatch(name or ""):
        raise FormatError("A music file is an .adx name of up to 31 characters (letters, digits, _ . -)")
    return name


def check_price(price):
    if isinstance(price, bool) or not isinstance(price, int) or not 0 <= price <= PRICE_MAX:
        raise FormatError(f"The price is a whole number of Meseta from 0 to {PRICE_MAX}")
    return price


def parse(text):
    """The runtime's reading of caelum_music.txt, strictly: a line the runtime would skip is an error here."""
    out = empty()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        key, rest = parts[0], (parts[1].strip() if len(parts) > 1 else "")
        try:
            if key == "price":
                if out["price"] is not None or not rest.isdigit():
                    raise FormatError
                out["price"] = check_price(int(rest))
            elif key == "music":
                number, file, *label = rest.split(None, 2)
                if not number.isdigit() or not FIRST_MUSIC <= int(number) <= LAST_MUSIC or int(number) in out["music"]:
                    raise FormatError
                out["music"][int(number)] = (check_file(file), check_label(label[0] if label else file))
            elif key == "jukebox":
                file, *label = rest.split(None, 1)
                if len(out["jukebox"]) >= MAX_SONGS:
                    raise FormatError
                out["jukebox"].append((check_file(file), check_label(label[0]) if label else ""))
            elif key in ("stage", "map"):
                number, file = rest.split()
                n = int(number, 0)
                if not 0 <= n < (STAGES if key == "stage" else 0x10000) or n in out[key + "s"]:
                    raise FormatError
                out[key + "s"][n] = check_file(file)
            else:
                raise FormatError
        except (FormatError, ValueError):
            raise FormatError(f"{SPEC}: bad line {line!r}") from None
    return out


def serialize(music):
    lines = [HEADER]
    if music["price"] is not None:
        lines.append(f"price {music['price']}\n")
    lines += [f"music {n} {file} {label}\n" for n, (file, label) in sorted(music["music"].items())]
    lines += [f"jukebox {file} {label}".rstrip() + "\n" for file, label in music["jukebox"]]
    lines += [f"stage {n:#04x} {file}\n" for n, file in sorted(music["stages"].items())]
    lines += [f"map {n} {file}\n" for n, file in sorted(music["maps"].items())]
    return "".join(lines).encode("utf-8")


def is_empty(music):
    return music["price"] is None and not music["music"] and not music["jukebox"] and not music["stages"] and not music["maps"]


def spec_asset(project):
    return next((a for a in project.report["assets"][project.disc_count:] if a["name"] == SPEC), None)


def load(project):
    """The project's music list at this point of the history (empty() without one)."""
    if project is None:
        return empty()
    asset = spec_asset(project)
    if asset is None or not project.new_file_present(asset["id"]):
        return empty()
    digest = project.edits[str(asset["id"])]
    cache = getattr(project, "_music_list_cache", None)
    if cache is None or cache[0] != digest:
        cache = project._music_list_cache = (digest, parse(project.object(digest).decode("utf-8")))
    import copy
    return copy.deepcopy(cache[1])


def song_label(music, file, label=""):
    """The label the runtime shows for a jukebox song: its own, the file's music line's, else the file name."""
    if label:
        return label
    return next((l for f, l in music["music"].values() if f == file), file)


# ---- tracks a song or a scene can use ----

def _disc_tracks(report):
    return {PurePosixPath(a["name"]).name.lower(): PurePosixPath(a["name"]).name for a in report["assets"][:report["assets_count"]]
            if a["depth"] == 0 and a.get("kind") == "ADX stream" and a["name"].lower().endswith(".adx")}


def project_tracks(project):
    """{lower name: name} of the ADX streams this project adds (present now)."""
    if project is None:
        return {}
    return {PurePosixPath(a["name"]).name.lower(): PurePosixPath(a["name"]).name for a in project.report["assets"][project.disc_count:]
            if a.get("kind") == "ADX stream" and project.new_file_present(a["id"])}


def choices(report, project=None):
    """[(file name, description)] of every track a jukebox song or a battle can play: the disc's music streams, then the
    project's new tracks (with their music number and label)."""
    music = load(project)
    numbers = {f.lower(): (n, l) for n, (f, l) in music["music"].items()}
    out = [(name, "stock track") for _, name in sorted(_disc_tracks(report).items())]
    for low, name in sorted(project_tracks(project).items()):
        n = numbers.get(low)
        out.append((name, f"new music {n[0]}: {n[1]}" if n else "track added by this project"))
    return out


def stock_songs(report, project=None):
    """[(song number 1..52, file, label)] of the jukebox's own songs: files from the DOL table, labels from the English
    text archive (text group 2, 0x178 + i) when the catalog has it, else the file name."""
    from . import music_catalog as mc
    _, files = mc.dol_of(report, project).find_table(*mc.TABLES["jukebox"][:2])
    labels = {}
    try:
        from . import text_archive
        assets = report["assets"]
        pr2 = next(a for a in assets if a["name"] == "TextEnglish.pr2.decoded")
        pr3 = next(a for a in assets if a["name"] == "TextEnglish.pr3.decoded")
        strings = text_archive.strings(mc.current_bytes(report, project, pr2["id"]), mc.current_bytes(report, project, pr3["id"]))
        labels = {i: strings.get((2, 0x178 + i), b"").decode("latin-1") for i in range(STOCK_SONGS)}
    except Exception:
        pass
    return [(i + 1, f, labels.get(i) or f) for i, f in enumerate(files or [])]


def track_exists(report, project, file):
    low = file.lower()
    return low in _disc_tracks(report) or low in project_tracks(project)


# ---- audio files for New Music ----

def ffmpeg_path():
    import shutil
    return shutil.which("ffmpeg")


def audio_types():
    """File dialog types New Music offers: WAV always, MP3 when FFmpeg is installed."""
    return [("WAV or MP3", "*.wav *.mp3"), ("WAV", "*.wav"), ("MP3", "*.mp3")] if ffmpeg_path() else [("WAV", "*.wav")]


def read_audio(path):
    """WAV bytes of a .wav (as is) or an .mp3 (decoded by FFmpeg to 16-bit stereo at 48 kHz). Raises FormatError."""
    import subprocess
    import tempfile
    from pathlib import Path
    path = Path(path)
    data = path.read_bytes()
    if path.suffix.lower() == ".wav":
        return data
    if path.suffix.lower() != ".mp3":
        raise FormatError("New Music takes a .wav file, or an .mp3 file when FFmpeg is installed")
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise FormatError("MP3 files need FFmpeg: install it, make sure it is on PATH, and restart the Modkit (or use a WAV file)")
    with tempfile.TemporaryDirectory(prefix="caelum_mp3_") as folder:
        source, target = Path(folder) / "in.mp3", Path(folder) / "out.wav"
        source.write_bytes(data)
        try:
            result = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(source), "-map_metadata", "-1", "-ac", "2",
                                     "-ar", "48000", "-c:a", "pcm_s16le", "-f", "wav", str(target)],
                                    capture_output=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise FormatError(f"FFmpeg could not run: {error}") from None
        if result.returncode or not target.is_file():
            raise FormatError("FFmpeg could not read this MP3 file:\n\n" + result.stderr.decode("utf-8", "replace").strip()[-300:])
        return target.read_bytes()


def describe_audio(wav):
    """One line about a WAV: channels, rate, length."""
    from . import adx
    w = adx.parse_wav(wav)
    return f"{w['channels']} channel(s), {w['rate']} Hz, {w['samples'] / max(1, w['rate']):.1f} s"


def suggest_name(project, stem):
    """A free new-track file name from a file's stem: letters, digits and _, up to 27 characters, + .adx."""
    base = re.sub(r"[^A-Za-z0-9_]", "_", stem)[:27].strip("_") or "new_music"
    taken = set(_disc_tracks(project.report)) | set(project_tracks(project)) | {
        PurePosixPath(a["name"]).name.lower() for a in project.report["assets"][project.disc_count:]}
    name, n = base + ".adx", 2
    while name.lower() in taken:
        tail = f"_{n}"
        name, n = base[:27 - len(tail)] + tail + ".adx", n + 1
    return name


# ---- edits (one Undo step each) ----

def save(project, music, files=(), removing=(), note="Music list"):
    """Store the music list (and add files [(path, kind, bytes)] / remove added files) as one Undo step."""
    for n, (file, _) in music["music"].items():
        if not FIRST_MUSIC <= n <= LAST_MUSIC:
            raise FormatError(f"Music numbers run from {FIRST_MUSIC} to {LAST_MUSIC}")
    if len(music["jukebox"]) > MAX_SONGS:
        raise FormatError(f"The jukebox takes at most {MAX_SONGS} added songs")
    adding = {PurePosixPath(p).name.lower() for p, *_ in files}
    removed_names = {project.report["assets"][i]["name"].lower() for i in removing}
    used = [f for f, _ in music["music"].values()] + [f for f, _ in music["jukebox"]] + list(music["stages"].values()) + list(music["maps"].values())
    for file in used:
        if file.lower() in removed_names or not (file.lower() in adding or track_exists(project.report, project, file)):
            raise FormatError(f"{file} is neither on the disc nor added by this project")
    spec = spec_asset(project)
    present = spec is not None and project.new_file_present(spec["id"])
    data = None if is_empty(music) else serialize(music)
    edits, files = {}, list(files)
    if data is not None:
        if present:
            edits[spec["id"]] = data
        else:
            files.append((SPEC, KIND, data))
    if files:
        if removing:
            raise FormatError("Adding and removing files is two steps")
        return project.add_files(files, edits, note=note)
    changes = dict(project.edits)
    for i in removing:
        changes.pop(str(i), None)
    if data is None:
        if present:
            changes.pop(str(spec["id"]), None)
            removing = list(removing) + [spec["id"]]
    else:
        changes[str(spec["id"])] = project.store(data)
    project.change(changes, removing={str(i) for i in removing})
    return []


def set_jukebox(project, price, songs):
    """The jukebox's price (None = the game's 100) and its added songs [(file, label or "")], one Undo step."""
    music = load(project)
    music["price"] = None if price is None or price == STOCK_PRICE else check_price(price)
    music["jukebox"] = [(check_file(f), check_label(l) if l else "") for f, l in songs]
    save(project, music, note="Jukebox edited")


def free_number(music):
    return next((n for n in range(FIRST_MUSIC, LAST_MUSIC + 1) if n not in music["music"]), None)


def new_music(project, file_name, wav, label, jukebox=False, note=""):
    """Add a new track (ADX encoded from the WAV, as Add Track does) with its music number and label, optionally as a
    jukebox song too, as one Undo step. Returns (music number, asset id, conversion note)."""
    from . import music_catalog as mc
    if not NEW_FILE_NAME.fullmatch(file_name or ""):
        raise FormatError("A new track's file name is 1 to 27 letters, digits or _ followed by .adx")
    label = check_label(label)
    music = load(project)
    number = free_number(music)
    if number is None:
        raise FormatError(f"This project already uses every music number up to {LAST_MUSIC}")
    data, conversion = mc.new_track_bytes(wav)
    music["music"][number] = (file_name, label)
    if jukebox:
        if len(music["jukebox"]) >= MAX_SONGS:
            raise FormatError(f"The jukebox takes at most {MAX_SONGS} added songs")
        music["jukebox"].append((file_name, ""))
    ids = save(project, music, files=[(file_name, "ADX stream", data)], note=note or f"New music {number}: {label}")
    return number, ids[0], conversion


def rename_music(project, number, label):
    music = load(project)
    if number not in music["music"]:
        raise FormatError(f"Music {number} is not in this project")
    music["music"][number] = (music["music"][number][0], check_label(label))
    save(project, music, note=f"Music {number} renamed")


def users(project, file):
    """Where the project uses a track: [description]."""
    from . import music_catalog as mc
    music = load(project)
    low = file.lower()
    out = [f"jukebox song {STOCK_SONGS + 1 + k}" for k, (f, _) in enumerate(music["jukebox"]) if f.lower() == low]
    out += [f"battle stage {s:#04x}" for s, f in music["stages"].items() if f.lower() == low]
    out += [f"battle map {m}" for m, f in music["maps"].items() if f.lower() == low]
    number = next((n for n, (f, _) in music["music"].items() if f.lower() == low), None)
    if number is not None:
        for (side, chapter), ids in mc.chapters(project.report, project).items():
            for asset_id in ids:
                site = mc.story_site(mc.current_bytes(project.report, project, asset_id), project.report["assets"][asset_id]["name"])
                if site and site[1] == number:
                    out.append(f"{'Hunters' if side == 'hero' else 'Arkz'} chapter {chapter} city")
                    break
    return out


def remove_music(project, number):
    """Remove a new music track: its line, its jukebox / stage / map lines and its ADX file (when the project added
    it). A story chapter whose city plays it must choose another track first (its script holds the number)."""
    music = load(project)
    if number not in music["music"]:
        raise FormatError(f"Music {number} is not in this project")
    file = music["music"][number][0]
    chapters = [u for u in users(project, file) if u.endswith(" city")]
    if chapters:
        raise FormatError(f"Music {number} plays in {', '.join(chapters)}; choose another track there first (Choose Track…)")
    del music["music"][number]
    low = file.lower()
    music["jukebox"] = [(f, l) for f, l in music["jukebox"] if f.lower() != low]
    music["stages"] = {s: f for s, f in music["stages"].items() if f.lower() != low}
    music["maps"] = {m: f for m, f in music["maps"].items() if f.lower() != low}
    asset = next((a for a in project.report["assets"][project.disc_count:]
                  if a.get("kind") == "ADX stream" and a["name"].lower() == low and project.new_file_present(a["id"])), None)
    save(project, music, removing=[asset["id"]] if asset else [], note=f"Music {number} removed")


def set_stage_music(project, stage, file):
    """Battle stage `stage` plays `file` (None = its own track again), one Undo step."""
    if not 0 <= stage < STAGES:
        raise FormatError(f"Battle stages are 0 to {STAGES - 1}")
    music = load(project)
    if file is None:
        music["stages"].pop(stage, None)
    else:
        music["stages"][stage] = check_file(file)
    save(project, music, note=f"Stage {stage:#04x} music")


def set_map_music(project, map_number, file):
    """Battles on map `map_number` play `file` (None = the stage's track again), one Undo step."""
    if not 0 <= map_number < 0x10000:
        raise FormatError("A battle map number is 0 to 65535")
    music = load(project)
    if file is None:
        music["maps"].pop(map_number, None)
    else:
        music["maps"][map_number] = check_file(file)
    save(project, music, note=f"Map {map_number} music")


def check(project):
    """Build check: every file the list names is on the disc or added by the project."""
    music = load(project)
    for file in [f for f, _ in music["music"].values()] + [f for f, _ in music["jukebox"]] + list(music["stages"].values()) + list(music["maps"].values()):
        if not track_exists(project.report, project, file):
            raise FormatError(f"{SPEC} names {file}, which is neither on the disc nor in this project: fix it in Edit Jukebox… or Undo")
