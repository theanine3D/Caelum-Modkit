"""Edit Episode Text… window: the messages of one character episode file (episode_text.py). Left: the messages the
commands show (message 0 is the unused placeholder); right: the selected message with {page} / {wait} codes. Apply
keeps the change in the window; Save to Project stores the file as one Undo step."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import episode_text as et, uistate
from .formats import FormatError


class EpisodeTextWindow:
    def __init__(self, root, project, asset_id, on_change):
        self.project, self.asset_id, self.on_change = project, asset_id, on_change
        asset = project.report["assets"][asset_id]
        if not et.is_episode(asset):
            raise FormatError("Select a character episode script (Scenario/<name><NN>_<language>.bin)")
        self.lang = et.language(asset["name"])
        self.data = et.current(project.report, project, asset_id)
        self.raw = list(et.parse(self.data)["messages"])
        self.edited = {}
        self.window = w = tk.Toplevel(root)
        w.title(f"Episode text · {asset['name'].rsplit('/', 1)[-1]}")
        uistate.center(w, 1000, 640, (820, 480));w.transient(root)
        ttk.Label(w, padding=(10, 8, 10, 4), wraplength=960, justify="left", foreground="#555",
                  text="Each message is what one \"show message\" command of the scene displays. {page} starts a new speech "
                       "page, {wait} waits for the button (and ends the page), a line break breaks the line; \\t starts a colour "
                       "code (\\tC1 highlight, \\tC0 normal). A page may continue in the next message. Pages, pictures and "
                       "music keep their timing. This file is one language; the other languages have their own.").pack(fill="x")
        body = ttk.Frame(w, padding=(10, 0, 10, 0));body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1);body.rowconfigure(0, weight=1)
        self.listbox = tk.Listbox(body, width=42, exportselection=False, activestyle="none")
        self.listbox.grid(row=0, column=0, sticky="ns")
        add_scrollbars(self.listbox)
        right = ttk.Frame(body, padding=(10, 0, 0, 0));right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1);right.rowconfigure(1, weight=1)
        self.heading = tk.StringVar();ttk.Label(right, textvariable=self.heading).grid(row=0, column=0, sticky="w")
        self.text = tk.Text(right, wrap="word", undo=True, font=("TkDefaultFont", 11))
        self.text.grid(row=1, column=0, sticky="nsew", pady=4)
        self.note = tk.StringVar();ttk.Label(right, textvariable=self.note, foreground="#900", wraplength=560).grid(row=2, column=0, sticky="w")
        bar = ttk.Frame(right);bar.grid(row=3, column=0, sticky="w", pady=(4, 0))
        ttk.Button(bar, text="Apply", command=self.apply).pack(side="left")
        ttk.Button(bar, text="Restore Message", command=self.restore_message).pack(side="left", padx=6)
        buttons = ttk.Frame(w, padding=10);buttons.pack(fill="x")
        ttk.Button(buttons, text="Close", command=self.close).pack(side="right")
        ttk.Button(buttons, text="Save to Project", command=self.save).pack(side="right", padx=6)
        self.listbox.bind("<<ListboxSelect>>", lambda _: self.select())
        self.current = None
        self.fill()
        if self.listbox.size():
            self.listbox.selection_set(0);self.select()
        w.protocol("WM_DELETE_WINDOW", self.close)

    def message(self, index):
        return self.raw[index]

    def fill(self):
        self.listbox.delete(0, "end");self.rows = []
        for i in range(1, len(self.raw)):   # message 0: the placeholder no command shows
            try:
                shown = et.to_display(self.message(i), self.lang)
                preview = shown.replace(et.PAGE, "").replace(et.WAIT, " ").replace("\n", " ").strip()
            except FormatError:
                preview = "(bytes the editor cannot show)"
            self.listbox.insert("end", f"{i:2d}{'*' if i in self.edited else ' '} {preview[:60]}")
            self.rows.append(i)

    def select(self):
        sel = self.listbox.curselection()
        if not sel:return
        self.current = self.rows[sel[0]]
        self.text.configure(state="normal");self.text.delete("1.0", "end")
        try:
            self.text.insert("1.0", et.to_display(self.message(self.current), self.lang))
            self.note.set("")
        except FormatError as error:
            self.note.set(str(error));self.text.configure(state="disabled")
        self.heading.set(f"Message {self.current} of {len(self.raw) - 1} · language {self.lang}")

    def apply(self):
        if self.current is None or str(self.text.cget("state")) == "disabled":return
        try:
            raw = et.from_display(self.text.get("1.0", "end-1c"), self.lang)
        except FormatError as error:
            messagebox.showerror("Episode text", str(error), parent=self.window);return
        long = et.long_lines([raw], self.lang)
        self.note.set(f"{len(long)} line(s) are longer than any line of the game's episodes in this language "
                      f"({et.STOCK_WIDTH[self.lang]}); the text box does not wrap, check it in game." if long else "")
        if raw != self.raw[self.current]:
            self.raw[self.current] = raw;self.edited[self.current] = True
            index = self.rows.index(self.current)
            self.fill();self.listbox.selection_set(index);self.listbox.see(index)

    def restore_message(self):
        if self.current is None:return
        stock = et.parse(et.current(self.project.report, None, self.asset_id))["messages"][self.current]
        self.text.configure(state="normal");self.text.delete("1.0", "end")
        try:self.text.insert("1.0", et.to_display(stock, self.lang))
        except FormatError:pass
        self.note.set("The game's text is in the box; press Apply to keep it.")

    def changes(self):
        original = et.parse(self.data)["messages"]
        return {i: et.to_display(raw, self.lang) for i, raw in enumerate(self.raw) if raw != original[i]}

    def save(self):
        try:
            changed = et.save(self.project, self.asset_id, self.changes())
        except FormatError as error:
            messagebox.showerror("Episode text", str(error), parent=self.window);return
        self.data = et.current(self.project.report, self.project, self.asset_id);self.edited = {}
        self.fill()
        if changed:self.on_change()
        messagebox.showinfo("Episode text", "Saved to the project (one Undo step)." if changed else "Nothing changed.", parent=self.window)

    def close(self):
        if self.changes() and not messagebox.askyesno("Episode text", "Close without saving the applied changes?", parent=self.window):
            return
        self.window.destroy()
