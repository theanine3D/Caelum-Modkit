"""Existing mesh parsers run in a bounded child process, never on the UI thread."""
from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

from .catalog import resolve
from .formats import FormatError


def decode_mesh(data, kind):
    import bml
    if kind == "Scene collision REL":
        from .scene_collision import Collision
        mesh=Collision(data,'collision.rel').preview()
        if not mesh['faces']:raise FormatError('The collision layer has no triangles')
        # This worker's IPC is JSON; the linked scene renderer owns its
        # cyan texture directly, while standalone collision stays geometry-only.
        return {key:mesh[key] for key in ('vertices','faces','cull')}|{'kind':kind,'materials':'Read-only native collision'}
    elif "REL" in kind:
        vertices, faces = bml.extract_rel(data)
    else:
        vertices, faces = bml.extract_model(data)
    if not vertices or not faces:
        raise FormatError("The current mesh reader did not decode geometry for this variant")
    if len(vertices) > 250000 or len(faces) > 500000:
        raise FormatError("Mesh exceeds prototype preview budget")
    if any(len(v) != 3 or not all(math.isfinite(n) for n in v) for v in vertices):
        raise FormatError("Non-finite vertex coordinates")
    if any(len(f) != 3 or any(not 0 <= i < len(vertices) for i in f) for f in faces):
        raise FormatError("Invalid triangle indices")
    return {"vertices": vertices, "faces": faces, "kind": kind, "materials": "geometry-only prototype"}


def mesh_preview(report, asset_id):
    data = resolve(report, asset_id)
    kind = report["assets"][asset_id]["kind"]
    with tempfile.TemporaryDirectory(prefix="caelum_modkit_preview_") as folder:
        folder = Path(folder)
        (folder / "input.bin").write_bytes(data)
        worker = Path(__file__).parents[1] / "modkit.py"
        process = subprocess.run([sys.executable, str(worker), "mesh-worker", str(folder / "input.bin"),
                                  str(folder / "mesh.json"), kind], capture_output=True, text=True, timeout=12,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if process.returncode:
            raise FormatError((process.stderr or process.stdout or "Mesh decoding failed")[-1500:])
        return json.loads((folder / "mesh.json").read_text())
