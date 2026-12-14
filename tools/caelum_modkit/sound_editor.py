"""Sound effect samples of one MusyX group."""

from .scroll_frame import add_scrollbars
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .table_sort import SortableTreeview
from . import adx, audio_backend, musyx, uistate


class SoundEditor:
    def __init__(self, root, project, asset_id, changed, select=None, search=""):
        initial_search = search or ""   # the Audio tab's hint search (Episode I&II); `search` is the frame below
        self.project, self.asset_id, self.changed = project, asset_id, changed
        self.playing = None
        self.window = window = tk.Toplevel(root)
        window.title(f"Sound Effects · {project.report['assets'][asset_id]['name']}")
        window.geometry("960x560")
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)
        self.tree = SortableTreeview(window, columns=("id", "fx", "rate", "length", "loop", "state", "used"), show="headings", selectmode="browse")
        for key, label, width in (("id", "Sample", 60), ("fx", "FX", 70), ("rate", "Rate", 60), ("length", "Seconds", 60), ("loop", "Loop", 45), ("state", "State", 70), ("used", "Requested by (hint)", 440)):
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew", padx=8, pady=8)
        scroll = ttk.Scrollbar(window, command=self.tree.yview)
        scroll.grid(row=1, column=1, sticky="ns", pady=8)
        add_scrollbars(self.tree, vertical=scroll)
        search = ttk.Frame(window)
        search.grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=(8, 0))
        ttk.Label(search, text="Search").pack(side="left")
        self.search = tk.StringVar(value=initial_search)
        self.search.trace_add("write", lambda *_: self.refresh())
        ttk.Entry(search, textvariable=self.search, width=40).pack(side="left", padx=6)
        self.tree.configure(yscrollcommand=scroll.set)
        buttons = ttk.Frame(window)
        buttons.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8)
        for label, command in (("Play / Stop", self.play), ("Export WAV…", self.export), ("Import WAV…", self.import_wav),
                               ("Restore Sample", self.restore), ("Undo", lambda: self.history("undo")),
                               ("Redo", lambda: self.history("redo")), ("Close", self.close)):
            ttk.Button(buttons, text=label, command=command).pack(side="left", padx=3, pady=6)
        ttk.Label(window, text="FX numbers come from the sound bank. \"Requested by\" lists game functions found calling that effect: a hint about its use, not an "
                               "official name, and blank when the request is indirect. Use Play to confirm. Other WAV formats are converted if FFmpeg is installed. Imports are lossy.",
                  wraplength=930).grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))
        loop = ttk.Frame(window)
        loop.grid(row=5, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))
        ttk.Label(loop, text="Loop start (m:ss, blank = no loop):").pack(side="left")
        self.loop_text = tk.StringVar()
        ttk.Entry(loop, textvariable=self.loop_text, width=12).pack(side="left", padx=6)
        ttk.Button(loop, text="Apply Loop", command=self.apply_loop).pack(side="left")
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.show_loop())
        self.tree.bind("<Double-1>", lambda event: self.play() if self.tree.identify_row(event.y) else None)   # as Play / Stop
        self.note = tk.StringVar()
        ttk.Label(window, textvariable=self.note, wraplength=930).grid(row=4, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        if select is not None and self.tree.exists(str(select)):   # opened on one sample (Audio tab: Battle announcer)
            self.tree.selection_set(str(select));self.tree.see(str(select))
        chosen = lambda: bool(self.tree.selection())
        uistate.track(window, {"Play / Stop": lambda: chosen() or bool(self.playing), "Export WAV…": chosen, "Import WAV…": chosen, "Apply Loop": chosen,
                               "Restore Sample": lambda: chosen() and self.tree.set(self.tree.selection()[0], "state") == "Modified",
                               "Undo": lambda: project.can_undo, "Redo": lambda: project.can_redo})

    def refresh(self):
        chosen = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        needle = self.search.get().strip().lower()
        for row in self.project.sound_samples(self.asset_id):
            fx = ", ".join(map(str, row["fx"]))
            used = ", ".join(name.removeprefix("PSO3_") for name in row["callers"])
            if needle and needle not in f"{row['id']} {fx} {used}".lower():
                continue
            self.tree.insert("", "end", iid=str(row["index"]), values=(
                row["id"], fx, row["rate"], f"{row['samples']/row['rate']:.2f}", "Yes" if musyx.loop_of(row) else "No",
                "Modified" if row["modified"] else "Stock", used))
        if chosen and self.tree.exists(chosen[0]):
            self.tree.selection_set(chosen[0])

    def show_loop(self):
        chosen = self.tree.selection()
        if not chosen:
            self.loop_text.set("")
            return
        row = next(r for r in self.project.sound_samples(self.asset_id) if r["index"] == int(chosen[0]))
        loop = musyx.loop_of(row)
        self.loop_text.set(adx.format_time(loop[0], row["rate"]) if loop else "")

    def apply_loop(self):
        index = self.selected()
        if index is None:
            return
        def run():
            self.project.set_sound_loop(self.asset_id, index, self.loop_text.get())
            self.edited()
            self.show_loop()
        self.action(run)

    def selected(self):
        chosen = self.tree.selection()
        if not chosen:
            messagebox.showinfo("Select a sample", "Select a sample first.", parent=self.window)
            return None
        return int(chosen[0])

    def action(self, callback):
        try:
            callback()
        except Exception as error:
            messagebox.showerror("Sound effect", str(error), parent=self.window)

    def edited(self):
        self.changed()
        self.refresh()

    def stop(self):
        if self.playing:
            self.playing[0].close()
            self.playing[1].cleanup()
            self.playing = None
            return True
        return False

    def play(self):
        if self.playing and not self.playing[0].stopped():
            self.stop()
            return
        self.stop()
        index = self.selected()
        if index is None:
            return
        def run():
            folder = tempfile.TemporaryDirectory(prefix="caelum_play_")
            path = Path(folder.name)/"play.wav"
            path.write_bytes(self.project.export_sound(self.asset_id, index))
            backend = audio_backend.create("caelum_sound_editor")
            backend.open(path)
            self.playing = (backend, folder)
            backend.play()
        self.action(run)

    def export(self):
        index = self.selected()
        if index is None:
            return
        ident = self.tree.set(str(index), "id")
        path = filedialog.asksaveasfilename(parent=self.window, defaultextension=".wav", initialfile=f"sample_{ident}.wav", filetypes=[("WAV", "*.wav")])
        if path:
            self.action(lambda: Path(path).write_bytes(self.project.export_sound(self.asset_id, index)))

    def import_wav(self):
        index = self.selected()
        if index is None:
            return
        path = filedialog.askopenfilename(parent=self.window, filetypes=[("WAV", "*.wav")])
        if path:
            def run():
                self.project.import_sound(self.asset_id, index, Path(path).read_bytes())
                self.edited()
                self.note.set("Imported" + (f": {self.project.import_note}." if self.project.import_note else "."))
            self.action(run)

    def restore(self):
        index = self.selected()
        if index is None:
            return
        def run():
            self.project.restore_sound(self.asset_id, index)
            self.edited()
        self.action(run)

    def history(self, name):
        def run():
            getattr(self.project, name)()
            self.edited()
        self.action(run)

    def close(self):
        self.stop()
        self.window.destroy()
