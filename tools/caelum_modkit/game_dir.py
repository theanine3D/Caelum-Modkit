"""Where Caelum (the game executable) is: the folder the Modkit shares files and subfolders with.

A released Modkit sits in the same folder as Caelum.exe and finds it there. A development copy may run from elsewhere;
the launch parameter -gamedir PATH (also --gamedir) names Caelum's folder explicitly. Order:
  1. -gamedir PATH, when given (it must hold the Caelum executable, else the Modkit says so at start);
  2. the folder the Modkit was started from (the launcher's folder / the working directory) and the folder of the
     Modkit program itself, when either holds the Caelum executable;
  3. the development player folder of this repository (caelum/player).
"""
import os, sys
from pathlib import Path

EXECUTABLE = "Caelum.exe" if os.name == "nt" else "Caelum"
_chosen = {"path": None, "explicit": None, "error": None}


def has_game(folder):
    return folder is not None and (Path(folder) / EXECUTABLE).is_file()


def candidates():
    here = Path(__file__).resolve()
    program = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else here.parents[1]
    return [Path.cwd(), program, here.parent, here.parents[2] / "caelum" / "player"]


def set_explicit(path):
    """The -gamedir value (None: not given). Returns an error text when it does not hold Caelum, else None."""
    _chosen["explicit"] = Path(path).expanduser() if path else None
    _chosen["error"] = None
    if path and not has_game(_chosen["explicit"]):
        _chosen["error"] = f"-gamedir {path}: no {EXECUTABLE} in that folder"
    return _chosen["error"]


def find():
    """Caelum's folder, or None when no candidate holds the executable."""
    if _chosen["explicit"] is not None:
        return _chosen["explicit"] if has_game(_chosen["explicit"]) else None
    return next((c for c in candidates() if has_game(c)), None)


def error():
    return _chosen["error"]


def describe():
    folder = find()
    if folder is None:
        return f"Caelum not found ({error()})" if error() else f"Caelum not found: start the Modkit from Caelum's folder or pass -gamedir"
    how = "-gamedir" if _chosen["explicit"] is not None else "found automatically"
    return f"Caelum: {folder} ({how})"


def split_argv(argv):
    """Take -gamedir PATH / --gamedir PATH / -gamedir=PATH out of argv: (gamedir or None, remaining args)."""
    out, value, i = [], None, 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("-gamedir", "--gamedir"):
            if i + 1 >= len(argv):raise SystemExit("-gamedir needs the path of Caelum's folder")
            value = argv[i + 1];i += 2;continue
        if arg.startswith(("-gamedir=", "--gamedir=")):
            value = arg.split("=", 1)[1];i += 1;continue
        out.append(arg);i += 1
    return value, out
