"""Episode I&II modpack contents: the changed disc files and texture replacements an Episode I&II project's Build Modpack
puts into its ZIP (Project.build; the same ZIP and mod.txt as an Episode III modpack, with game=ep12 / ep12plus).

Copies of one file: the game opens an area's GSL archive and reads a member from it before a loose disc file of the
same name (gsl.py, PSO3_Adx_LoadFileBlocking 0x80059594), and one name is often stored in several GSLs and loose. An
edited file therefore goes to every copy whose stock bytes equal the edited copy's stock bytes (same name, ignoring
case), so the game sees the edit whichever copy it reads. A copy with different stock bytes keeps its own bytes and is
named in a note; a copy the project edited itself keeps its own edit.

Texture edits become content-matched PNGs (textures.dolphin_names: Dolphin's tex1_ naming) under texturepack/, unless
the bank grew (more textures than stock), which only a rebuilt file can carry."""
from __future__ import annotations

import hashlib
import io
from pathlib import PurePosixPath

from .formats import FormatError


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
    """{"files": {disc path: bytes}, "textures": {png name: bytes}, "rows": [{path, bytes, sha256, stock_sha256, note}],
    "notes": [text]} of an Episode I&II project. Nothing is written. progress(fraction, message) may raise to cancel."""
    from . import game_profiles
    from .gsl import layout as gsl_layout, rebuild as gsl_rebuild, verify as gsl_verify
    from .textures import dolphin_names, image

    def step(fraction, message):
        if progress is not None:
            progress(fraction, message)

    report = project.report
    if not game_profiles.is_ep12(report):
        raise FormatError("This is for Episode I&II projects.")
    if not project.edits:
        raise FormatError("The project has no edits, so there is nothing to put in the modpack.")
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
            # A texture edit: content-matched PNGs (only the textures that differ from stock). A loose GVR (an AFS
            # member or a .gvr file of its own) has no native writer, so it always goes here.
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
                                      "them the same picture (textures are matched by content)")
                if names[0] not in textures:
                    for number_of_name, name in enumerate(names):
                        textures[name] = data
                        rows.append({"path": "texturepack/" + name, "bytes": len(data), "sha256": _sha(data), "stock_sha256": "",
                                     "note": f"texture {index} of {editable['name']}" + (
                                         "" if number_of_name == 0 else " (the same picture under the other name)")})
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
    # An edited sound.bin needs PsoV3.dol's bank size and CRC tables to match it, or the game skips the banks (ep12_sound).
    sound = next(((path, entry) for path, entry in files.items() if PurePosixPath(path).name.lower() == "sound.bin"), None)
    if sound is not None and _sha(sound[1][1]) != assets[sound[1][0]]["sha256"]:
        from . import ep12_sound
        stock_sound = resolve(report, sound[1][0])
        dol_asset = next((a for a in assets if a["depth"] == 0 and a["name"].lower() == "psov3.dol"), None)
        if dol_asset is None:
            raise FormatError("The disc has no PsoV3.dol, so an edited sound.bin cannot be matched to the executable")
        dol_path = dol_asset["locator"][0]["path"]
        dol = files[dol_path][1] if dol_path in files else bytes(resolve(report, dol_asset["id"]))
        files[dol_path] = (dol_asset["id"], ep12_sound.patch(dol, stock_sound, sound[1][1]))
        notes.append("PsoV3.dol carries the edited sound banks' sizes and CRCs (the game loads a bank only when both "
                     "match)")
        bigger = ep12_sound.grown(stock_sound, sound[1][1])
        if bigger:
            notes.append("Sound bank files larger than stock: " + ", ".join(bigger) + "; the game reads each into "
                         "memory, so much larger banks may not fit (not checked in the game)")
    for path, (asset_id, data) in sorted(files.items()):
        asset = assets[asset_id]
        if len(data) > 256 << 20:
            raise FormatError(f"{path} would be {len(data)} bytes; the limit is 256 MiB")
        if _sha(data) == asset["sha256"]:
            continue
        mirrored = asset_id not in roots and asset_id not in explicit
        note = "same edit as another copy" if mirrored and asset["depth"] == 0 else (
            "archive rebuilt around changed members" if path.lower().endswith(".gsl") else "")
        rows.append({"path": path, "bytes": len(data), "sha256": _sha(data), "stock_sha256": asset["sha256"], "note": note})
    files = {path: data for path, (asset_id, data) in files.items() if _sha(data) != assets[asset_id]["sha256"]}
    if not files and not textures:
        raise FormatError("The project's edits give the disc's own bytes back, so there is nothing to put in the modpack.")
    rows.sort(key=lambda r: r["path"].lower())
    return {"files": files, "textures": textures, "rows": rows, "notes": sorted(set(notes))}


def game_line(report):
    """mod.txt's game= value of an Episode I&II pack: ep12plus for the Plus builds, else ep12 (Caelum loads only packs
    without it or with game=ep3)."""
    return "ep12plus" if "plus" in str(report["identity"].get("build", "")) else "ep12"


def pack_outputs(project, progress=None):
    """(outputs {folded name: (zip entry, bytes)}, manifest rows) for Project.build: the changed disc files at the ZIP's
    root by their file name (a modpack replaces a disc file by its name), texture edits under texturepack/."""
    from .formats import ascii_fold
    result = plan(project, progress=progress)
    collisions = project.report.get("basename_collisions") or {}
    outputs, manifest = {}, []
    stock = {r["path"]: r for r in result["rows"]}
    for path, data in sorted(result["files"].items()):
        base = PurePosixPath(path).name;folded = ascii_fold(base)
        if folded in collisions or folded in outputs:
            raise FormatError(f"Two disc files are named {base}; a modpack replaces files by name, so this one cannot be "
                              "shipped")
        outputs[folded] = (base, data)
        manifest.append({"path": path, "entry": base, "stock_sha256": stock[path]["stock_sha256"], "sha256": _sha(data),
                         "bytes": len(data), **({"note": stock[path]["note"]} if stock[path]["note"] else {})})
    for name, data in sorted(result["textures"].items()):
        entry = "texturepack/" + name
        outputs[entry] = (entry, data)
        manifest.append({"entry": entry, "sha256": _sha(data), "bytes": len(data)})
    return outputs, manifest, result["notes"]
