"""Where the Modkit keeps its own files. The Modkit is portable: it never writes to the user profile (no LOCALAPPDATA,
APPDATA, ~/.cache) or to the system temp folder.

    <Modkit root>/modkit_data/            settings (modkit_settings.json), recent projects, last disc
    <Modkit root>/modkit_data/index/      disc index cache (index_cache.py)
    <Modkit root>/modkit_data/characters/ character catalog cache (character_catalog.py)
    <Modkit root>/modkit_data/tmp/        temporary files: Python's tempfile and the programs the Modkit starts

<Modkit root> is the folder that holds tools/caelum_modkit (in a release: Caelum/modkit). CAELUM_MODKIT_DATA
(environment) names another folder instead (tests use it to keep their files apart).
"""
import os, shutil, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMP_MAX_AGE = 24 * 3600      # leftovers of a run that did not clean up (a crash, a killed helper) go after a day


def folder():
    value = os.environ.get("CAELUM_MODKIT_DATA")
    return Path(value) if value else ROOT / "modkit_data"


def temp_folder():
    return folder() / "tmp"


def use_private_temp():
    """Point tempfile and the environment of child processes (TMP / TEMP / TMPDIR) at modkit_data/tmp, and remove
    leftovers older than a day. Called once when the Modkit starts (tools/modkit.py)."""
    tmp = temp_folder()
    tmp.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for item in tmp.iterdir():
        try:
            if now - item.stat().st_mtime > TEMP_MAX_AGE:
                shutil.rmtree(item) if item.is_dir() and not item.is_symlink() else item.unlink()
        except OSError:
            pass
    for name in ("TMP", "TEMP", "TMPDIR"):
        os.environ[name] = str(tmp)
    tempfile.tempdir = str(tmp)
    return tmp


def adopt_old_settings():
    """Once: copy the settings files a Modkit from before the portable layout kept in the user profile
    (%LOCALAPPDATA%\\CaelumModkit, ~/.cache/CaelumModkit), when modkit_data has none yet. Only reads there."""
    if os.environ.get("CAELUM_MODKIT_DATA"):
        return []
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or (os.path.join(os.environ["HOME"], ".cache") if os.environ.get("HOME") else None)
    if not base:
        return []
    old, new, copied = Path(base) / "CaelumModkit", folder(), []
    for name in ("modkit_settings.json", "recent_projects.json", "last_disc.json"):
        if (old / name).is_file() and not (new / name).exists():
            try:
                new.mkdir(parents=True, exist_ok=True)
                shutil.copy2(old / name, new / name)
                copied.append(name)
            except OSError:
                pass
    return copied
