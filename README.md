# Caelum Modkit

<img width="1288" height="383" alt="image" src="https://github.com/user-attachments/assets/f29f7d8a-457b-4bd5-beea-cadb41696fb8" />

The Caelum Modkit is the modding tool for **[Caelum](https://www.github.com/theanine3d/Caelum)**, the PC port of
Phantasy Star Online Episode III: C.A.R.D. Revolution. It opens your own copy of the game disc, lets you edit models,
scenes, textures, audio, text, cards, quests and more, and builds modpacks that Caelum loads. Originally intended
to support only Episode 3, it now also has support for Episode 1&2 as well.

This repository holds the Modkit's source code only. No game files are included: the Modkit reads everything from a
disc image you provide (ISO, GCM, or RVZ).

If you need help with the Modkit, you can ask for help on [Discord](https://discord.gg/j58wXpf2Ru).

## How it works
The Modkit always opens your disc image in read-only mode. Files on your disc are never modified. Instead, a Modkit
project works similar to a Git repo. Changes to any files are saved to a Modkit project folder, and when ready,
a modder can build the changes into a shareable, compact, Modpack (.zip) file. A Caelum Modpack is simply a .zip file
containing modified files that override the original ones on the disc, along with a metadata text file (mod.txt) that
contains some basic details about the mod (like the title, author, version number, etc.)

Currently, [Caelum](https://www.github.com/theanine3d/Caelum) is the only PSO client that can load these modpacks.
Developers working on their own PSO recomp/decomp projects are welcome to add Caelum Modpack support to their project.
Developers who have done so are welcome to contact [me](https://discord.com/users/178020359382106113); I'd be happy to list your modpack-supporting PSO client here.

## Encrypted Modpacks
The Caelum Modkit can also (optionally) build an encrypted modpack, for use with [Teaserv](https://www.github.com/theanine3d/teaserv). Encrypted modpacks
are provided by a server when a player connects, and a server-specific key allows a modified PSO client to decrypt and load
their contained data. This functions as a form of content protection, allowing servers to protect their server-exclusive content.

## Running

Start `Caelum Modkit.exe` (Windows) or `caelum-modkit` (Linux), or run `python tools/modkit.py` directly. Open your
disc image, create a project and use Build Modpack to make a pack for Caelum.

## Build Requirements

- Python 3.11 or newer, with Tk and Pillow (`pip install pillow`).
- To build the native helpers:
  - Windows: MinGW-w64 (g++ and gcc). `tar` (part of Windows 10 and newer).
  - Linux: g++ and a C compiler, `libgl-dev`, `libx11-dev`; for running, `python3-tk`, `python3-pil`,
    `python3-pil.imagetk` (Debian/Ubuntu package names).

## Compiling

Windows (PowerShell):

```powershell
tools\build_modkit.ps1 -Compiler C:\path\to\mingw64\bin\g++.exe
```

Without `-Compiler`, the script uses `%CAELUM_MINGW%\bin\g++.exe` when `CAELUM_MINGW` is set, else `g++` on PATH.
It builds the helpers into `tools/caelum_modkit/bin/`, downloads libnod's official release package once (pinned
by SHA-256) and writes the launcher `tools/caelum_modkit/Caelum Modkit.exe`.

Linux:

```sh
sh tools/build_modkit.sh
```

This builds the helpers and writes the launcher script `tools/caelum_modkit/caelum-modkit`.

## Layout

- `tools/caelum_modkit/` - the Modkit (Python package, native helper sources, data tables, translations).
- `tools/` - the entry point, build scripts and the disc / archive readers the Modkit shares with Caelum.
- `caelum/`, `DolRecomp/src/core/`, `ghidra_scripts/` - the Caelum sources the helpers compile with and the
  symbol table the creature card sounds use. They are copies from the Caelum repository.
- `third_party/xxhash/` - xxHash (BSD 2-Clause).

## Licence

GPL v3 (see `LICENSE`). Included third-party code keeps its own licence: DolRecomp (`DolRecomp/LICENSE`),
Monocypher (`caelum/shared/monocypher/LICENCE.md`), xxHash (`third_party/xxhash/LICENSE`). libnod is downloaded
at build time under its own licence.

## Acknowledgments
Expanded support for Episode 1&2 was made possible by the [Ep1&2 Decomp](https://github.com/zeroz41/pso-decomp) project.
Thanks to zeroz41 and the other contributors for their work on it.