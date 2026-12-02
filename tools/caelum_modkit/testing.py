"""Test in Caelum (Build Modpack window, after a successful build): start Caelum straight into the game with the
newly built modpack installed and enabled.

- Caelum runs from its own folder (game_dir.find(); nothing is copied there, no player files are duplicated).
- The modpack goes into a test mods folder of its own, project/test-runs/<run>/mods, with its ".enabled" sidecar;
  PSO_MODS points Caelum at that folder (gfx/pso_mods.cpp catalog()), so only this pack is active and the player's own
  Mods page, installed packs and enable switches stay as they are.
- The player's memory cards are copied into the run (saves/card_a and card_b, swapped when the player's caelum.ini
  has [misc] swap_memory_cards=1) and Caelum uses the copies (--card-dir, PSO_CARD_B_DIR; launcher_boot.c): the test
  starts from the player's own saves and cannot change them.
- PSO_RESET_BOOT=1 is the overlay Reset path of launcher_boot.c: the launcher's main menu is skipped and the game
  boots with the player's settings (window, video, disc from caelum.ini).
"""
import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from .formats import FormatError


def _swapped(player):
    """[misc] swap_memory_cards of the player's caelum.ini (launcher_boot.c: slot A uses card_b when set)."""
    try:
        section = ''
        ini = Path(player) / 'caelum.ini'
        if not ini.is_file():
            ini = Path(player) / 'pso_recomp.ini'   # a Caelum folder from before 2026-11-29
        for line in ini.read_text(encoding='utf-8', errors='replace').splitlines():
            line = line.strip()
            if line.startswith('[') and line.endswith(']'):
                section = line[1:-1].strip().lower()
            elif section == 'misc' and line.split('=', 1)[0].strip().lower() == 'swap_memory_cards':
                return line.split('=', 1)[1].strip() not in ('', '0')
    except OSError:
        pass
    return False


def _copy_cards(source, target):
    target.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        for file in source.iterdir():
            if file.is_file():
                shutil.copy2(file, target / file.name)


def prepare(project, built_zip, player=None):
    """(Caelum executable, run folder, command line, environment) for a test of an already built modpack ZIP."""
    from . import game_dir
    player = Path(player) if player else game_dir.find()
    executable = game_dir.EXECUTABLE
    if player is None or not (player / executable).is_file():
        raise FormatError((game_dir.error() or "Caelum was not found") + ". Start the Modkit from Caelum's folder, or launch it "
                          "with -gamedir followed by that folder.")
    built_zip = Path(built_zip)
    if not built_zip.is_file():
        raise FormatError(f"The built modpack {built_zip} is no longer there")
    run = project.root / "test-runs" / (time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6])
    mods = run / "mods"
    mods.mkdir(parents=True)
    shutil.copy2(built_zip, mods / built_zip.name)
    (mods / (built_zip.name + ".enabled")).write_text("enabled\n", encoding="utf-8")
    swap = _swapped(player)
    slot_a, slot_b = ("card_b", "card_a") if swap else ("card_a", "card_b")
    _copy_cards(player / "saves" / slot_a, run / "cards" / "card_a")
    _copy_cards(player / "saves" / slot_b, run / "cards" / "card_b")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PSO_")}
    env.update(PSO_MODS=str(mods), PSO_RESET_BOOT="1", PSO_CARD_B_DIR=str(run / "cards" / "card_b"))
    command = [str(player / executable), "--card-dir", str(run / "cards" / "card_a")]
    return player / executable, run, command, env


def launch(project, built_zip, player=None):
    """Start Caelum on the built modpack (see the module text); returns the run folder."""
    executable, run, command, env = prepare(project, built_zip, player)
    process = subprocess.Popen(command, cwd=executable.parent, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))   # no console window behind it
    (run / "run.json").write_text(json.dumps({"pid": process.pid, "caelum": str(executable), "modpack": str(built_zip),
                                             "cards_copied_from": str(executable.parent / "saves"),
                                             "skips_launcher_menu": True}, indent=2), encoding="utf-8")
    return run
