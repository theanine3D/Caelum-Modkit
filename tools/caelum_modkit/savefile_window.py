"""File > Savefile Tools: the characters in Caelum's memory-card saves, exported as skinned glTF.

The window lists every character found in the saves folder (savefiles.scan: name, class, section ID, level, region,
card); ticked characters are built the way the NPCs tab builds a named appearance - the game's own part, texture and
proportion selection over the loaded disc, no project needed (character_catalog.custom_records), with the editor's body
proportions applied as the class's native shapes (character_gltf.shape_keys) - and written to a chosen folder, one
.glb each. Export only: nothing writes to a save.
"""
from __future__ import annotations

from .scroll_frame import add_scrollbars

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import game_dir, savefiles

TICK, UNTICK = "☑", "☐"


def default_folder():
    """Caelum's saves folder (game_dir), or None."""
    game = game_dir.find()
    return Path(game) / "saves" if game is not None and (Path(game) / "saves").is_dir() else None


def safe_stem(text):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in text).strip("_") or "character"


class SavefileTools:
    """The Savefile Tools window. app: the Modkit (its report, project and motion library)."""

    def __init__(self, app, folder=None):
        self.app = app
        self.events = queue.Queue()
        self.characters, self.problems, self.ticked = [], [], set()
        self.busy = False
        self.folder = Path(folder) if folder else default_folder()
        self.window = top = tk.Toplevel(app.root)
        top.title("Savefile Tools")
        top.geometry("900x520")
        top.minsize(720, 380)
        top.transient(app.root)
        outer = ttk.Frame(top, padding=10)
        outer.pack(fill="both", expand=True)
        head = ttk.Frame(outer)
        head.pack(fill="x")
        self.folder_text = tk.StringVar()
        ttk.Label(head, text="Saves folder:").pack(side="left")
        ttk.Label(head, textvariable=self.folder_text).pack(side="left", padx=(6, 0), fill="x", expand=True)
        ttk.Button(head, text="Choose Folder…", command=self.choose_folder).pack(side="right")
        ttk.Button(head, text="Rescan", command=self.rescan).pack(side="right", padx=(0, 6))
        ttk.Label(outer, wraplength=860, justify="left", foreground="#555", text=(
            "Characters found in Episode III memory-card saves (PSO3_CHARACTER with its PSO3_SYSTEM). Tick the ones to "
            "export and press Export GLTF: each becomes a skinned .glb with its class's parts, colours and the body "
            "proportions set in character creation (as shape keys). Models and textures come from the loaded disc.")
                  ).pack(fill="x", pady=(8, 6))
        # The list and its scrollbar are children of their own frame: a widget packed with in_= into a frame created
        # after it stays below that frame in the stacking order, and the frame hid the list (Modkit 0.6.65).
        body = self.body = ttk.Frame(outer)
        body.pack(fill="both", expand=True)
        columns = ("tick", "name", "class", "section", "level", "region", "save", "slot")
        self.tree = ttk.Treeview(body, columns=columns, show="headings", selectmode="browse", height=12)
        for key, label, width, anchor in (("tick", "", 34, "center"), ("name", "Name", 170, "w"), ("class", "Class", 110, "w"),
                                          ("section", "Section ID", 110, "w"), ("level", "Level", 60, "center"),
                                          ("region", "Region", 70, "w"), ("save", "Card", 150, "w"), ("slot", "Slot", 50, "center")):
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, anchor=anchor, stretch=key in ("name", "save"))
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        add_scrollbars(self.tree, vertical=scroll)
        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<space>", lambda _e: self.toggle(self.tree.focus()))
        foot = ttk.Frame(outer)
        foot.pack(fill="x", pady=(8, 0))
        ttk.Button(foot, text="Select All", command=lambda: self.set_all(True)).pack(side="left")
        ttk.Button(foot, text="Select None", command=lambda: self.set_all(False)).pack(side="left", padx=(6, 0))
        # On by default and shared with the other glTF exports (NPCs, creatures, items: app.include_animations).
        self.animations = tk.BooleanVar(value=getattr(app, "include_animations", True))
        ttk.Checkbutton(foot, text="Include animations", variable=self.animations).pack(side="left", padx=(16, 0))
        ttk.Button(foot, text="Close", command=self.close).pack(side="right")
        self.export_button = ttk.Button(foot, text="Export GLTF", command=self.export)
        self.export_button.pack(side="right", padx=(0, 6))
        self.status = tk.StringVar()
        ttk.Label(outer, textvariable=self.status, wraplength=860, justify="left").pack(fill="x", pady=(6, 0))
        top.protocol("WM_DELETE_WINDOW", self.close)
        self.update_buttons()
        self.rescan()
        self.poll()

    # ---- scanning ----
    def choose_folder(self):
        chosen = filedialog.askdirectory(parent=self.window, title="Choose the saves folder",
                                         initialdir=str(self.folder or Path.home()))
        if chosen:
            self.folder = Path(chosen)
            self.rescan()

    def rescan(self):
        if self.busy:
            return
        self.tree.delete(*self.tree.get_children())
        self.characters, self.ticked = [], set()
        if self.folder is None:
            self.folder_text.set("(not found)")
            self.status.set("Caelum's saves folder was not found: choose the folder that holds the memory cards (saves).")
            self.update_buttons()
            return
        self.folder_text.set(str(self.folder))
        self.status.set("Reading the saves…")
        self.busy = True
        self.update_buttons()
        folder = self.folder
        threading.Thread(target=lambda: self.events.put(("scanned", savefiles.scan(folder))), daemon=True).start()

    def show(self, characters, problems):
        self.characters, self.problems = characters, problems
        for index, c in enumerate(characters):
            self.tree.insert("", "end", iid=str(index), values=(UNTICK, c["name"], c["class"], c["section_id"], c["level"],
                                                                 c["region"], c["save"], c["slot"] + 1))
        text = f"{len(characters)} character(s) in {len({(c['file']) for c in characters})} save(s)." if characters else \
            "No Episode III characters found in this folder."
        if problems:
            text += " Not read: " + "; ".join(problems)
        self.status.set(text)

    # ---- ticking ----
    def on_click(self, event):
        row = self.tree.identify_row(event.y)
        if row and self.tree.identify_column(event.x) == "#1":
            self.toggle(row)
            return "break"
        return None

    def toggle(self, row):
        if not row:
            return
        if row in self.ticked:
            self.ticked.discard(row)
        else:
            self.ticked.add(row)
        self.tree.set(row, "tick", TICK if row in self.ticked else UNTICK)
        self.update_buttons()

    def set_all(self, on):
        for row in self.tree.get_children():
            if on:
                self.ticked.add(row)
            else:
                self.ticked.discard(row)
            self.tree.set(row, "tick", TICK if on else UNTICK)
        self.update_buttons()

    def update_buttons(self):
        ready = bool(self.ticked) and not self.busy and self.app.report is not None
        self.export_button.state(["!disabled"] if ready else ["disabled"])

    # ---- export ----
    def export(self, folder=None):
        if not self.ticked or self.busy:
            return
        target = folder or filedialog.askdirectory(parent=self.window, title="Choose a folder for the glTF files",
                                                   initialdir=str(getattr(self.app, "gltf_folder", None) or Path.home()))
        if not target:
            return
        target = Path(target)
        self.app.gltf_folder = str(target)
        chosen = [self.characters[int(row)] for row in sorted(self.ticked, key=int)]
        report = self.app.report
        self.app.include_animations = wanted = self.animations.get()
        library = self.app.motion_library() if wanted else None
        self.busy = True
        self.update_buttons()
        self.status.set(f"Exporting {len(chosen)} character(s)" + (" with animations…" if library else "…"))
        threading.Thread(target=self.export_work, args=(report, chosen, target, library, wanted), daemon=True).start()

    def export_work(self, report, chosen, target, library, wanted=False):
        from . import character_assembly, character_catalog, character_gltf
        written, failed = [], []
        if wanted and library is None:   # say so instead of writing rest-pose files silently
            failed.append(("animations", "the player motion library is unavailable"
                           + (f" ({self.app.motions_error})" if getattr(self.app, "motions_error", None) else "")
                           + "; files were written without animations"))
        try:
            items = [{"table": f"save:{c['save']}:{c['game_code']}", "index": c["slot"], "name": c["name"],
                      "visual": c["record"]} for c in chosen]
            records = character_catalog.custom_records(report, items)
        except Exception as error:
            self.events.put(("exported", ([], [("all", str(error))], target)))
            return
        used = set()
        for c, record in zip(chosen, records):
            try:
                stem = f"{safe_stem(c['name'])}_{c['class']}"
                name, n = stem, 2
                while name.casefold() in used or (target / (name + ".glb")).exists():
                    name, n = f"{stem}_{n}", n + 1
                used.add(name.casefold())
                assembly = character_assembly.assemble(report, record)
                shapes, weights = character_gltf.shape_keys(report, record)
                motions = None
                if library is not None:
                    from . import character_motion, motion_catalog
                    motions = motion_catalog.export_motions(report, library, record.get("class_index"), character_motion.decode)
                glb, _info = character_gltf.export(assembly, report, shapes=shapes, shape_weights=weights, motions=motions)
                path = target / (name + ".glb")
                path.write_bytes(glb)
                written.append(path)
                self.events.put(("progress", f"Exported {len(written)} of {len(chosen)}: {path.name}"))
            except Exception as error:
                failed.append((c["name"], str(error)))
        self.events.put(("exported", (written, failed, target)))

    def finish(self, written, failed, target):
        text = f"Wrote {len(written)} file(s) to {target}." if written else "Nothing was written."
        if failed:
            text += " Failed: " + "; ".join(f"{n}: {e}" for n, e in failed)
        self.status.set(text)
        if failed and not getattr(self.app, "quiet_dialogs", False):
            messagebox.showwarning("Savefile Tools", text, parent=self.window)

    # ---- plumbing ----
    def poll(self):
        if not self.window.winfo_exists():
            return
        while True:
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "scanned":
                self.busy = False
                self.show(*data)
            elif kind == "progress":
                self.status.set(data)
            elif kind == "exported":
                self.busy = False
                self.finish(*data)
            self.update_buttons()
        self.window.after(100, self.poll)

    def close(self):
        if self.busy and not messagebox.askyesno("Savefile Tools", "An export is still running. Close anyway?", parent=self.window):
            return
        self.app.savefile_tools = None
        self.window.destroy()
