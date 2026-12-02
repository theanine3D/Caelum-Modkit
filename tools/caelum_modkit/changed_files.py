"""Build Changed Files: the output of an Episode I&II project (pso_ep3_caelum_modkit_ep12.md section 6).

Caelum and its modpacks run only Episode III, and the Modkit does not patch discs (user decision 2026-11-13), so an
Episode I&II project writes a NEW folder:

    files/<disc path>                     every disc file the project changed, rebuilt whole, in disc layout (the
                                          same layout as Dolphin's "Extract Entire Disc" files/ folder)
    Load/Textures/<game ID>/tex1_*.png    a Dolphin texture pack for texture edits (no disc change needed)
    changed_files.txt                     what was written: path, size, SHA-256, stock SHA-256, the build profile

Copies of one file: the game opens an area's GSL archive and reads a member from it before a loose disc file of the
same name (gsl.py, PSO3_Adx_LoadFileBlocking 0x80059594; question 2 of the plan), and one name is often stored in
several GSLs and loose. An edited file therefore goes to every copy whose stock bytes equal the edited copy's stock
bytes (same name, ignoring case), so the game sees the edit whichever copy it reads. A copy with different stock bytes
keeps its own bytes and is listed in changed_files.txt; a copy the project edited itself keeps its own edit.

Texture edits go to the Dolphin texture pack (textures.dolphin_names: Dolphin's tex1_ naming, matched by texture
content), unless native_textures is set or the bank grew (more textures than stock), which only a rebuilt file can
carry."""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
from pathlib import Path, PurePosixPath

from .formats import FormatError

TEXT_NAME = "changed_files.txt"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _copies(report):
    """name (folded) -> [copy], every whole-file copy on the disc: ('loose', asset id) for a disc file, ('gsl', member
    asset id) for a GSL member (the member's parent is its archive)."""
    out = {}
    for asset in report["assets"]:
        steps = asset.get("locator") or []
        if asset["depth"] == 0 and len(steps) == 1 and steps[0].get("op") == "file" and not steps[0].get("new"):
            if asset["name"].lower().endswith(".gsl"):
                continue
            out.setdefault(PurePosixPath(asset["name"]).name.lower(), []).append(("loose", asset["id"]))
        elif asset["depth"] == 1 and len(steps) == 2 and steps[1].get("container") == "gsl":
            out.setdefault(asset["name"].lower(), []).append(("gsl", asset["id"]))
    return out


def plan(project, *, native_textures=False, progress=None):
    """What Build Changed Files writes: {"files": {disc path: bytes}, "textures": {png name: bytes},
    "rows": [manifest row], "notes": [text]}. Nothing is written. progress(fraction, message) may raise to cancel."""
    from . import game_profiles
    from .gsl import layout as gsl_layout, rebuild as gsl_rebuild, verify as gsl_verify
    from .textures import dolphin_names, image

    def step(fraction, message):
        if progress is not None:
            progress(fraction, message)

    report = project.report
    if not game_profiles.is_ep12(report):
        raise FormatError("Build Changed Files is for Episode I&II projects; Episode III projects build a Caelum modpack.")
    if project.dirty:
        raise FormatError("Save the project before building")
    if not project.edits:
        raise FormatError("The project has no edits, so there are no changed files to write.")
    assets = report["assets"]
    textures, rows, notes = {}, [], []
    roots = {}           # root asset id -> rebuilt bytes (disc files and GSL archives)
    edit_keys = list(project.edits)
    for number, key in enumerate(edit_keys):
        asset_id = int(key)
        asset = assets[asset_id]
        step(0.05 + 0.6 * number / max(1, len(edit_keys)),
             f"Building {PurePosixPath(asset['name']).name} ({number + 1} of {len(edit_keys)})…")
        if project.is_new_file(asset_id):
            raise FormatError(f"{asset['name']} is a file the project added; Episode I&II projects cannot add files yet.")
        editable = project.editable_asset(asset_id)
        if (project.png_built(editable) and not project.grown_bank(asset_id)
                and (not native_textures or project.loose_texture(editable))):
            # A texture edit: content-matched PNGs for Dolphin (only the textures that differ from stock). A loose
            # GVR (an AFS member or a .gvr file of its own) has no native writer, so it always goes here.
            stock, updated = project.bank_bytes(asset_id, stock=True), project.bank_bytes(asset_id)
            from .formats import children
            for index, _ in enumerate(children("stock.gvm", stock)):
                before, after = image(stock, index), image(updated, index)
                if before.tobytes() == after.tobytes():
                    continue
                names = dolphin_names(stock, index)
                output = io.BytesIO()
                after.save(output, format="PNG")
                data = output.getvalue()
                if names[0] in textures and textures[names[0]] != data:
                    raise FormatError(f"Two texture edits change the same disc texture ({names[0]}) differently; make "
                                      "them the same picture (Dolphin matches textures by content)")
                if names[0] not in textures:
                    for number_of_name, name in enumerate(names):
                        textures[name] = data
                        rows.append({"path": "Load/Textures/" + report["identity"]["disc_id"] + "/" + name,
                                     "bytes": len(data), "sha256": _sha(data), "stock_sha256": "",
                                     "note": f"texture {index} of {editable['name']}" + (
                                         "" if number_of_name == 0 else " (the same picture under Dolphin's other name)")})
            continue
        root_id = project.root_id(editable)
        if root_id in roots:
            continue   # parent_bytes rebuilt every edit under this root at once
        root_id, data = project.parent_bytes(asset_id, native_formats=True, skip_png=not native_textures)
        roots[root_id] = data

    # Changed copies: whole files whose bytes differ from stock (a loose file, or a member of a rebuilt GSL).
    step(0.7, "Finding the other copies of the changed files…")
    changed = {}   # copy asset id -> new bytes
    for root_id, data in roots.items():
        root = assets[root_id]
        if root["name"].lower().endswith(".gsl"):
            members = {m["ordinal"]: m for m in gsl_layout(data)}
            for member in (a for a in assets if a["parent"] == root_id and a["depth"] == 1):
                m = members[member["locator"][1]["ordinal"]]
                payload = data[m["offset"]:m["offset"] + m["size"]]
                if _sha(payload) != member["sha256"]:
                    changed[member["id"]] = payload
        elif _sha(data) != root["sha256"]:
            changed[root_id] = data
    copies = _copies(report)
    explicit = set(changed)
    targets = dict(changed)
    for copy_id in sorted(explicit):
        source = assets[copy_id]
        name = PurePosixPath(source["name"]).name
        for kind, other_id in copies.get(name.lower(), []):
            if other_id == copy_id:
                continue
            other = assets[other_id]
            where = f"{assets[other['parent']]['name']} member {other['name']}" if kind == "gsl" else other["name"]
            if other["sha256"] != source["sha256"]:
                notes.append(f"{where} is another copy of {name} with different contents; it was not changed (edit it "
                             "too if the game reads that copy)")
            elif other_id in explicit:
                if changed[other_id] != changed[copy_id]:
                    notes.append(f"{where} and {source['name']} were edited differently; each keeps its own edit")
            elif other_id in targets and targets[other_id] != changed[copy_id]:
                raise FormatError(f"Two edits would write different bytes to {where}; edit only one copy of {name}")
            else:
                targets[other_id] = changed[copy_id]

    # Whole files to write: loose copies as they are, GSL members inside their rebuilt archive.
    step(0.8, "Rebuilding the archives…")
    files = {}
    by_gsl = {}
    for copy_id, data in targets.items():
        copy = assets[copy_id]
        if copy["depth"] == 0:
            files[copy["locator"][0]["path"]] = (copy_id, data)
        else:
            by_gsl.setdefault(copy["parent"], {})[copy["locator"][1]["ordinal"]] = data
    from .catalog import resolve
    for gsl_id, changes in sorted(by_gsl.items()):
        archive = assets[gsl_id]
        raw = resolve(report, gsl_id)
        if _sha(raw) != archive["sha256"]:
            raise FormatError(f"{archive['name']} on the disc does not match the project's catalog")
        result = gsl_rebuild(raw, changes)
        gsl_verify(raw, result, changes)
        files[archive["locator"][0]["path"]] = (gsl_id, result)
    for path, (asset_id, data) in sorted(files.items()):
        asset = assets[asset_id]
        if len(data) > 256 << 20:
            raise FormatError(f"{path} would be {len(data)} bytes; the limit is 256 MiB")
        if _sha(data) == asset["sha256"]:
            continue
        mirrored = asset_id not in roots and asset_id not in explicit
        note = "same edit as another copy" if mirrored and asset["depth"] == 0 else (
            "archive rebuilt around changed members" if path.lower().endswith(".gsl") else "")
        rows.append({"path": "files/" + path, "bytes": len(data), "sha256": _sha(data), "stock_sha256": asset["sha256"],
                     "note": note})
    files = {path: data for path, (asset_id, data) in files.items() if _sha(data) != assets[asset_id]["sha256"]}
    if not files and not textures:
        raise FormatError("The project's edits give the disc's own bytes back, so there are no changed files to write.")
    rows.sort(key=lambda r: r["path"].lower())
    return {"files": files, "textures": textures, "rows": rows, "notes": sorted(set(notes))}


def manifest_text(project, result):
    from . import VERSION, game_profiles
    identity = project.report["identity"]
    profile = game_profiles.describe(identity)
    disc_id = identity["disc_id"]
    lines = [f"Caelum Modkit {VERSION}: changed files of project {project.state['metadata'].get('name') or project.root.name}",
             f"Made from: {profile['label']} (disc {disc_id}, revision {identity.get('revision')}, PsoV3.dol SHA-256 "
             f"{identity.get('dol_sha256')})", ""]
    if result["files"]:
        lines += ["files/: copy these over the same paths of the disc's files (for example a folder made by Dolphin: "
                  "right-click the game > Properties > Filesystem > Extract Entire Disc), then start the extracted "
                  "game in Dolphin (open its sys/main.dol) or rebuild a disc image with your own disc tool.",
                  "Check each stock SHA-256 against your disc first: a file made from another build may not work there.", ""]
    if result["textures"]:
        lines += [f"Load/Textures/{disc_id}/: a Dolphin texture pack. Copy the {disc_id} folder into Dolphin's user "
                  "folder Load/Textures and turn on Graphics > Advanced > Load Custom Textures. It needs no disc "
                  "change; Dolphin matches the textures by content.", ""]
    if result["notes"]:
        lines += ["Notes:"] + ["- " + n for n in result["notes"]] + [""]
    lines.append("path\tbytes\tsha256\tstock_sha256\tnote")
    lines += [f"{r['path']}\t{r['bytes']}\t{r['sha256']}\t{r['stock_sha256']}\t{r['note']}" for r in result["rows"]]
    return "\n".join(lines) + "\n"


def output_folder(parent, name):
    """A new folder under parent: <name>_changed_files, then _2, _3 ... (an existing folder is never reused)."""
    parent = Path(parent)
    safe = "".join(c if c.isalnum() or c in "-_ ." else "_" for c in (name or "project")).strip(" .") or "project"
    for n in range(1, 1000):
        candidate = parent / (f"{safe}_changed_files" + (f"_{n}" if n > 1 else ""))
        if not candidate.exists():
            return candidate
    raise FormatError("Too many changed-files folders here; choose another folder")


def build(project, destination, *, native_textures=False, progress=None):
    """Write the changed-files folder at destination (a NEW folder); returns plan()'s result plus "folder"."""
    from .catalog import atomic_json

    def step(fraction, message):
        if progress is not None:
            progress(fraction, message)

    target = Path(destination).resolve()
    if target.exists():
        raise FormatError(f"{target} exists; Build Changed Files writes a NEW folder")
    if target == project.root or target.is_relative_to(project.root) or project.root.is_relative_to(target):
        raise FormatError("Choose a folder outside the project folder")
    result = plan(project, native_textures=native_textures, progress=progress)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name("." + target.name + ".tmp")
    if temporary.exists():
        shutil.rmtree(temporary)
    try:
        entries = [("files/" + path, data) for path, data in sorted(result["files"].items())]
        entries += [(f"Load/Textures/{project.report['identity']['disc_id']}/{name}", data) for name, data in sorted(result["textures"].items())]
        for number, (relative, data) in enumerate(entries):
            step(0.85 + 0.12 * number / max(1, len(entries)), f"Writing {relative} ({number + 1} of {len(entries)})…")
            path = temporary.joinpath(*PurePosixPath(relative).parts)
            if temporary not in path.parents:
                raise FormatError(f"Unsafe output path {relative}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (temporary / TEXT_NAME).write_bytes(manifest_text(project, result).encode("utf-8"))
        step(0.98, "Checking the written files…")
        for relative, data in entries:
            if temporary.joinpath(*PurePosixPath(relative).parts).read_bytes() != data:
                raise FormatError(f"{relative} did not read back as written")
        if target.exists():   # os.rename would replace an empty folder on Linux
            raise FormatError(f"{target} appeared while building; nothing was written there")
        os.rename(temporary, target)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary, ignore_errors=True)
    atomic_json(project.root / "last-changed-files.json",
                {"folder": str(target), "files": len(result["files"]), "textures": len(result["textures"]),
                 "rows": result["rows"], "notes": result["notes"]})
    step(1.0, "Done")
    return dict(result, folder=str(target))


def summary(result):
    """One line for the status bar / build window (pieces joined with " · ", each its own translation entry)."""
    parts = ["Changed files written", result["folder"],
             f"{len(result['files'])} disc file(s) in files/", f"{len(result['textures'])} texture(s) in the Dolphin texture pack"]
    if result["notes"]:
        parts.append(f"{len(result['notes'])} note(s) in {TEXT_NAME}")
    return " · ".join(parts)
