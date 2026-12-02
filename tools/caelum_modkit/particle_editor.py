"""Particle effect table editor (particleentry*.dat, Parameters tab): every field the game's own particle editor
offers, by record. The layout and field meanings are in particle_tables.py."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import particle_tables as pt, uistate
from .table_sort import SortableTreeview


def number(value):
    return f"{value:.6g}" if isinstance(value, float) else str(value)


class ParticleEditor:
    def __init__(self, root, project, asset_id, changed):
        self.project, self.asset_id, self.changed = project, asset_id, changed
        self.asset = project.report["assets"][asset_id]
        self.stock = project.particle_baseline(asset_id)
        self.base_id = pt.first_id(self.asset)
        self.load_textures()
        self.selected = None
        self.window = w = tk.Toplevel(root)
        w.title(f"Particle effects · {self.asset['name']} · Caelum Modkit")
        w.geometry("1240x800");w.minsize(1080, 680);w.transient(root);w.grab_set()
        w.columnconfigure(0, weight=2);w.columnconfigure(1, weight=5);w.rowconfigure(1, weight=1)
        top = ttk.Frame(w, padding=10);top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(top, text="Find name / id:").pack(side="left")
        self.query = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.query, width=24);entry.pack(side="left", padx=6)
        entry.bind("<Return>", lambda _: self.refresh())
        for title, action in (("Filter", self.refresh), ("Undo", lambda: self.action(project.undo)),
                              ("Redo", lambda: self.action(project.redo)), ("Save Project", lambda: self.action(project.save))):
            ttk.Button(top, text=title, command=action).pack(side="left", padx=4)
        left = ttk.Frame(w);left.grid(row=1, column=0, sticky="nsew", padx=(10, 0))
        self.tree = SortableTreeview(left, columns=("mode", "texture"), selectmode="browse")
        self.tree.heading("#0", text="Id · name");self.tree.column("#0", width=190)
        self.tree.heading("mode", text="Mode");self.tree.column("mode", width=70)
        self.tree.heading("texture", text="Texture");self.tree.column("texture", width=150)
        bar = ttk.Scrollbar(left, command=self.tree.yview);bar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=bar.set);self.tree.pack(fill="both", expand=True)
        add_scrollbars(self.tree, vertical=bar)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        right = ttk.Frame(w, padding=(10, 0, 10, 0));right.grid(row=1, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1);right.rowconfigure(2, weight=1)
        self.title = tk.StringVar(value="Select a particle effect")
        ttk.Label(right, textvariable=self.title, font=("TkDefaultFont", 10, "bold")).grid(row=0, column=0, sticky="w")
        # identity row: name, element mode, texture (with a preview)
        head = ttk.Frame(right);head.grid(row=1, column=0, sticky="ew", pady=(6, 4))
        self.vars = {"name": tk.StringVar(), "mode": tk.StringVar(), "texture": tk.StringVar()}
        ttk.Label(head, text="Name:").grid(row=0, column=0, sticky="w")
        ttk.Entry(head, textvariable=self.vars["name"], width=18).grid(row=0, column=1, sticky="w", padx=(4, 14))
        ttk.Label(head, text="Element mode:").grid(row=0, column=2, sticky="w")
        mode = ttk.Combobox(head, textvariable=self.vars["mode"], state="readonly", width=10,
                            values=[f"{i} {m}" for i, m in enumerate(pt.MODES)])
        mode.grid(row=0, column=3, sticky="w", padx=(4, 14))
        uistate.tooltip(mode, "Emit: billboard sprites flying out (spin, speed, gravity). Spiral: particles orbiting on a "
                              "second velocity. Vacuum: particles drawn toward a goal; can be drawn as streaks.")
        ttk.Label(head, text="Texture:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.texture_box = ttk.Combobox(head, textvariable=self.vars["texture"], state="readonly", width=46)
        self.texture_box.grid(row=1, column=1, columnspan=3, sticky="w", padx=(4, 0), pady=(6, 0))
        self.texture_box.bind("<<ComboboxSelected>>", lambda _: self.show_texture())
        self.preview = ttk.Label(head, text="", anchor="center", width=12)
        self.preview.grid(row=0, column=4, rowspan=2, padx=(16, 0))
        self.preview_image = None
        # the fields, grouped, in a scrolling area
        holder = ttk.Frame(right);holder.grid(row=2, column=0, sticky="nsew")
        holder.columnconfigure(0, weight=1);holder.rowconfigure(0, weight=1)
        background = ttk.Style().lookup("TFrame", "background") or w.cget("background")
        canvas = tk.Canvas(holder, highlightthickness=0, borderwidth=0, background=background)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.grid(row=0, column=0, sticky="nsew");scroll.grid(row=0, column=1, sticky="ns")
        form = ttk.Frame(canvas)
        window = canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
        canvas.bind("<Enter>", lambda _: canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(-e.delta // 120, "units")))
        canvas.bind("<Leave>", lambda _: canvas.unbind_all("<MouseWheel>"))
        form.columnconfigure(0, weight=1);form.columnconfigure(1, weight=1)
        self.hints = {}
        for g, group in enumerate(pt.GROUPS + ("Flags",)):
            box = ttk.LabelFrame(form, text=group, padding=6)
            box.grid(row=g // 2, column=g % 2, sticky="nsew", padx=4, pady=4)
            box.columnconfigure(2, weight=1)
            if group == "Flags":
                for r, (bit, label, name, what) in enumerate(pt.FLAGS):
                    var = self.vars[f"flag{bit}"] = tk.BooleanVar()
                    check = ttk.Checkbutton(box, text=f"{name}  [{label}]", variable=var)
                    check.grid(row=r, column=0, columnspan=3, sticky="w")
                    uistate.tooltip(check, what)
                continue
            fields = [f for f in pt.FIELDS if f[5] == group]
            for r, (key, offset, kind, label, name, _, what, (lo, hi)) in enumerate(fields):
                text = ttk.Label(box, text=name + ":")
                text.grid(row=r, column=0, sticky="w")
                var = self.vars[key] = tk.StringVar()
                field = ttk.Entry(box, textvariable=var, width=11)
                field.grid(row=r, column=1, sticky="w", padx=4, pady=1)
                hint = self.hints[key] = ttk.Label(box, text="", foreground="#666")
                hint.grid(row=r, column=2, sticky="w")
                tip = f"{what}\nGame editor: {label} (+0x{offset:02X}), its range {lo}..{hi}."
                uistate.tooltip(text, tip);uistate.tooltip(field, tip)
        buttons = ttk.Frame(right);buttons.grid(row=3, column=0, sticky="ew", pady=8)
        self.apply_button = ttk.Button(buttons, text="Apply Changes", command=self.apply)
        self.apply_button.pack(side="left", padx=(0, 6))
        self.restore_button = ttk.Button(buttons, text="Restore Effect", command=self.restore)
        self.restore_button.pack(side="left", padx=6)
        ttk.Button(buttons, text="Close", command=w.destroy).pack(side="left", padx=6)
        ttk.Label(right, foreground="#444", wraplength=760, text=(
            "Grey: the disc value. The ranges are the game's own particle editor's; other values are accepted. Ids "
            f"{'0x200-0x23F are this area' if self.base_id else '0x000-0x1FF are shared by every scene'}; the game "
            "keeps the table's size, so effects are edited, not added. Apply does not save the project.")).grid(
            row=4, column=0, sticky="w")
        self.status = tk.StringVar()
        ttk.Label(w, textvariable=self.status, padding=10, wraplength=1180).grid(row=2, column=0, columnspan=2, sticky="w")
        self.refresh()
        uistate.track(w, {**uistate.project_rules(project),
                          "Apply Changes": lambda: self.selected is not None,
                          "Restore Effect": lambda: self.selected is not None and self.modified(self.selected)})

    # textures: the GBIX global indices of effect_nt.gvm (particle_tables.textures)
    def load_textures(self):
        self.bank, self.texture_list = None, []
        asset = pt.texture_bank(self.project.report)
        if asset is not None:
            try:
                self.bank = self.project.baseline(asset["id"])
                self.texture_list = pt.textures(self.bank)
            except Exception:
                self.bank, self.texture_list = None, []
        self.texture_names = {g: n for g, n, _ in self.texture_list}
        self.texture_members = {g: m for g, _, m in self.texture_list}

    def texture_text(self, gbix):
        name = self.texture_names.get(gbix)
        return f"{name}  ({gbix})" if name else f"id {gbix}  (not in effect_nt.gvm: the game draws texture 0)"

    def texture_value(self, text):
        return int(text.rsplit("(", 1)[1].split(")")[0]) if "(" in text and not text.startswith("id ") else int(text.split()[1])

    def show_texture(self):
        self.preview.configure(image="", text="");self.preview_image = None
        text = self.vars["texture"].get()
        if not text or self.bank is None:
            return
        try:
            member = self.texture_members.get(self.texture_value(text), 0)
            from PIL import ImageTk
            from .textures import image
            picture = image(self.bank, member).copy()
            picture.thumbnail((72, 72))
            self.preview_image = ImageTk.PhotoImage(picture)
            self.preview.configure(image=self.preview_image)
        except Exception:
            self.preview.configure(text="(no preview)")

    def rows(self):
        return pt.records(self.project.particle_bytes(self.asset_id), self.base_id)

    def modified(self, index):
        start = index * pt.RECORD
        return self.project.particle_bytes(self.asset_id)[start:start + pt.RECORD] != self.stock[start:start + pt.RECORD]

    def refresh(self):
        self.current = self.rows();self.stock_rows = pt.records(self.stock, self.base_id)
        selected = self.selected
        self.tree.delete(*self.tree.get_children())
        query = self.query.get().casefold()
        for row in self.current:
            ident = f"0x{row['id']:03X}"
            if query and query not in f"{ident} {row['id']} {row['name']}".casefold():
                continue
            changed = self.modified(row["index"])
            mode = pt.MODES[row["mode"]] if row["mode"] < len(pt.MODES) else str(row["mode"])
            self.tree.insert("", "end", iid=str(row["index"]), text=f"{ident} · {row['name']}" + (" *" if changed else ""),
                             values=(mode, self.texture_names.get(row["texture"], f"id {row['texture']}")))
        self.selected = None
        if selected is not None and self.tree.exists(str(selected)):
            self.tree.selection_set(str(selected));self.tree.see(str(selected));self.select()
        edited = sum(self.modified(r["index"]) for r in self.current)
        self.status.set(f"{len(self.current)} effects ({edited} changed) · "
                        f"{'Unsaved project changes' if self.project.dirty else 'Project saved'} · Undo and Restore Effect are available.")

    def select(self, _=None):
        chosen = self.tree.selection()
        if not chosen:
            return
        self.selected = int(chosen[0])
        row, stock = self.current[self.selected], self.stock_rows[self.selected]
        self.title.set(f"0x{row['id']:03X} · {row['name']} · record {row['index']} at +0x{row['offset']:05X}")
        self.vars["name"].set(row["name"])
        self.vars["mode"].set(f"{row['mode']} {pt.MODES[row['mode']]}" if row["mode"] < len(pt.MODES) else str(row["mode"]))
        choices = [self.texture_text(g) for g, _, _ in self.texture_list]
        for value in (row["texture"], stock["texture"]):
            if self.texture_text(value) not in choices:
                choices.append(self.texture_text(value))
        self.texture_box.configure(values=choices)
        self.vars["texture"].set(self.texture_text(row["texture"]))
        for key, *_ in pt.FIELDS:
            self.vars[key].set(number(row["values"][key]))
            original = stock["values"][key]
            self.hints[key].configure(text=f"disc {number(original)}" + ("  (changed)" if original != row["values"][key] else ""))
        for bit, *_ in pt.FLAGS:
            self.vars[f"flag{bit}"].set(bool(row["flags"] >> bit & 1))
        self.show_texture()

    def changes(self):
        """The fields of the selected record that differ from what is stored now."""
        row = self.current[self.selected]
        out = {}
        name = self.vars["name"].get().strip()
        if name != row["name"]:
            out["name"] = name
        mode = int(self.vars["mode"].get().split()[0])
        if mode != row["mode"]:
            out["mode"] = mode
        texture = self.texture_value(self.vars["texture"].get())
        if texture != row["texture"]:
            out["texture"] = texture
        for key, offset, kind, label, title, *_ in pt.FIELDS:
            text = self.vars[key].get().strip()
            try:
                value = float(text) if kind == "f" else int(text)
            except ValueError:
                raise ValueError(f"{title}: '{text}' is not a {'number' if kind == 'f' else 'whole number'}")
            if kind == "f" and number(value) == number(row["values"][key]):
                continue   # unchanged as shown (the box rounds to 6 digits)
            if value != row["values"][key]:
                out[key] = value
        flags = row["flags"] & ~0x7F
        for bit, *_ in pt.FLAGS:
            flags |= int(self.vars[f"flag{bit}"].get()) << bit
        if flags != row["flags"]:
            out["flags"] = flags
        return out

    def action(self, callback):
        try:
            callback();self.changed();self.refresh()
        except Exception as error:
            messagebox.showerror("Cannot edit particle effects", str(error), parent=self.window)

    def apply(self):
        if self.selected is None:
            return
        def store():
            changes = self.changes()
            if changes:
                self.project.edit_particle(self.asset_id, self.selected, changes)
        self.action(store)

    def restore(self):
        if self.selected is not None:
            self.action(lambda: self.project.restore_particle(self.asset_id, self.selected))
