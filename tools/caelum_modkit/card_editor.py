"""A typed, existing-card stat editor; Apply participates in project history.

The project's new cards (New Card…, new_cards) are listed after the table's cards (rows new<id>, "new card"). Their
record is built from the base card and the wizard's values, so Apply stores the stats and names in the project's
caelum_new_cards.json (new_cards.add, one Undo step) and Restore puts the stats back to the base card's. Their
abilities start as the base card's; Edit Abilities changes them in the same file (new_cards.edit_effect)."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from .table_sort import SortableTreeview
from . import cards, uistate


MODES = ("0 · Not applicable", "1 · Absolute", "2 · Bonus", "3 · Negative", "4 · Special")


class CardEditor:
    def __init__(self, root, project, asset_id, changed, model_tab=None, open_model=None):
        self.project, self.asset_id, self.changed = project, asset_id, changed
        # model_tab(card) -> "Creatures" / "Items" / None; open_model(card) shows it there (card_models).
        self.model_tab, self.open_model = model_tab, open_model
        self.stock = project.card_baseline(asset_id)
        self.window = window = tk.Toplevel(root)
        window.title("Card stats · Caelum common gameplay rules")
        window.geometry("1100x620")
        window.minsize(920, 500)
        window.transient(root)
        window.grab_set()
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)
        top = ttk.Frame(window, padding=10)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(top, text="Find card:").pack(side="left")
        self.query = tk.StringVar()
        search = ttk.Entry(top, textvariable=self.query, width=35)
        search.pack(side="left", padx=7)
        search.bind("<Return>", lambda _: self.refresh())
        ttk.Button(top, text="Filter", command=self.refresh).pack(side="left")
        for title, action in (("Undo", self.undo), ("Redo", self.redo), ("Save Project", self.save)):
            ttk.Button(top, text=title, command=action).pack(side="left", padx=5)
        listing = ttk.Frame(window)
        listing.grid(row=1, column=0, sticky="nsew", padx=(10, 0))
        self.tree = SortableTreeview(listing, columns=("type", "cost", "hp", "ap", "tp", "mv"), selectmode="browse")
        self.tree.heading("#0", text="ID · Name")
        self.tree.column("#0", width=240)
        for key in ("type", "cost", "hp", "ap", "tp", "mv"):
            self.tree.heading(key, text=key.upper())
            self.tree.column(key, width=90 if key == "type" else 65, anchor="w")
        scroll = ttk.Scrollbar(listing, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        add_scrollbars(self.tree, vertical=scroll)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        # The sidebar scrolls when the window is shorter than its fields and buttons (it was clipped at 620 px).
        from .scroll_frame import scrolled
        side, holder = scrolled(window)
        side.grid(row=1, column=1, sticky="nsew", padx=10)
        form = ttk.LabelFrame(holder, text="Selected card", padding=12)
        form.pack(fill="both", expand=True)
        self.side = side
        self.selected = None
        self.selected_new = False   # the selection is one of the project's new cards
        self.new_cards, self.new_records = {}, {}
        self.title = tk.StringVar(value="Select a card")
        ttk.Label(form, textvariable=self.title, wraplength=250).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))
        self.cost = tk.StringVar()
        ttk.Label(form, text="Cost (0–7)").grid(row=1, column=0, sticky="w")
        ttk.Entry(form, textvariable=self.cost, width=8).grid(row=1, column=2, pady=6)
        self.modes, self.numbers = {}, {}
        for row, key in enumerate(("hp", "ap", "tp", "mv"), 2):
            ttk.Label(form, text=key.upper()).grid(row=row, column=0, sticky="w")
            mode, number = tk.StringVar(), tk.StringVar()
            options = MODES[:2] if key == "mv" else MODES
            ttk.Combobox(form, textvariable=mode, values=options, state="readonly", width=19).grid(row=row, column=1, padx=5, pady=6)
            ttk.Entry(form, textvariable=number, width=8).grid(row=row, column=2)
            self.modes[key], self.numbers[key] = mode, number
        self.names = {}
        for row, (key, label) in enumerate((("name_en", "English name"), ("short_en", "English short"), ("name_jp", "Japanese name"), ("short_jp", "Japanese short")), 6):
            ttk.Label(form, text=label).grid(row=row, column=0, sticky="w")
            self.names[key] = tk.StringVar()
            ttk.Entry(form, textvariable=self.names[key], width=24).grid(row=row, column=1, columnspan=2, sticky="ew", pady=3)
        ttk.Label(form, text="Can be used by").grid(row=10, column=0, sticky="nw")
        self.usable_text = tk.StringVar()
        ttk.Label(form, textvariable=self.usable_text, wraplength=180).grid(row=10, column=1, columnspan=2, sticky="w", pady=3)
        ttk.Label(form, text="Stat values: 0–127, or 999 for variable.\nStory Character HP = battle rule HP (15 if unset) + this value, limited to 1–99. Modes 1, 2 and 4 add it; mode 3 subtracts it.\nMovement: absolute 0–9 or not applicable.\nEdit Abilities opens existing effect slots.\nIDs are read-only. These names appear on battle card panels; the rules/GUIDE panel uses the Text tab, so edit both.", wraplength=270).grid(row=11, column=0, columnspan=3, pady=12, sticky="w")
        ttk.Button(form, text="Apply Card Changes", command=self.apply).grid(row=12, column=0, columnspan=3, sticky="ew", pady=5)
        ttk.Button(form, text="Restore Selected Card", command=self.restore).grid(row=13, column=0, columnspan=3, sticky="ew", pady=5)
        ttk.Button(form, text="Edit Abilities…", command=self.edit_effects).grid(row=14, column=0, columnspan=3, sticky="ew", pady=5)
        ttk.Button(form, text="Edit Class Limits…", command=self.edit_class_limits).grid(row=15, column=0, columnspan=3, sticky="ew", pady=5)
        ttk.Button(form, text="Open Model", command=self.show_model).grid(row=16, column=0, columnspan=3, sticky="ew", pady=5)
        ttk.Button(form, text="Close", command=window.destroy).grid(row=17, column=0, columnspan=3, sticky="ew", pady=5)
        self.status = tk.StringVar()
        ttk.Label(window, textvariable=self.status, padding=10).grid(row=2, column=0, columnspan=2, sticky="w")
        self.refresh()
        # Tall enough for every sidebar button when the screen allows; a shorter window scrolls the sidebar.
        window.update_idletasks()
        need = form.winfo_reqheight() + top.winfo_reqheight() + 60
        height = min(max(620, need), window.winfo_screenheight() - 120)
        if height > 620:
            window.geometry(f"1100x{height}")
        self.stock_rows ={int.from_bytes(r[:4], "big"): r for r in cards.records(self.stock)}
        chosen = lambda: self.selected is not None
        uistate.track(window, {**uistate.project_rules(project), "Apply Card Changes": chosen,
                               "Restore Selected Card": lambda: chosen() and (bool(self.new_cards[self.selected].get("stats"))
                                                                               if self.selected_new else
                                                                               self.current_row() != self.stock_rows[self.selected]),
                               "Edit Abilities…": lambda: chosen() and any(cards.active_effect(s) for s in cards.effect_slots(self.current_row())),
                               "Edit Class Limits…": lambda: chosen() and self.current_row()[0x44] == 2,   # item cards
                               "Open Model": lambda: chosen() and not self.selected_new and self.model_tab is not None and self.model_tab(self.selected) is not None})

    def show_model(self):
        """Close the window and show the selected card's creature or item model in its tab."""
        if self.selected is None or self.open_model is None or self.model_tab is None or self.model_tab(self.selected) is None:
            return
        card = self.selected
        self.window.destroy()
        self.open_model(card)

    def current_row(self):
        if self.selected_new:
            return self.new_records[self.selected]
        return next(r for r in self.rows if int.from_bytes(r[:4], "big") == self.selected)

    def refresh(self):
        data = self.project.card_bytes(self.asset_id)
        self.rows = cards.records(data)
        stock = cards.records(self.stock)
        selected = self.selected
        self.tree.delete(*self.tree.get_children())
        query = self.query.get().casefold()
        total = 0
        for index, row in enumerate(self.rows):
            ident = int.from_bytes(row[:4], "big")
            name = cards.name(row)
            if query not in f"{ident} {name} {cards.TYPES[row[0x44]]}".casefold():
                continue
            values = cards.values(row)
            self.tree.insert("", "end", iid=str(ident), text=f"{ident} · {name}" + (" *" if row != stock[index] else ""),
                             values=(cards.TYPES[row[0x44]], values["cost"], *[cards.stat_text(values[k]) for k in ("hp", "ap", "tp", "mv")]))
            total += 1
        from . import new_cards
        from .formats import FormatError
        try:
            self.new_cards = {c["id"]: c for c in new_cards.load(self.project)}
            table = new_cards.stock_table(self.project)
            self.new_records = {i: new_cards.make_record(table, c) for i, c in self.new_cards.items()}
        except FormatError:
            self.new_cards, self.new_records = {}, {}
        for ident, row in sorted(self.new_records.items()):
            name = cards.name(row)
            if query not in f"{ident} {name} {cards.TYPES[row[0x44]]} new card custom".casefold():
                continue
            values = cards.values(row)
            self.tree.insert("", "end", iid=f"new{ident}", text=f"{ident} · {name} (new card)",
                             values=(cards.TYPES[row[0x44]], values["cost"], *[cards.stat_text(values[k]) for k in ("hp", "ap", "tp", "mv")]))
            total += 1
        was_new = self.selected_new
        self.selected = None;self.selected_new = False
        self.title.set("Select a card")
        target = (f"new{selected}" if was_new else str(selected)) if selected is not None else None
        if target is not None and self.tree.exists(target):
            self.tree.selection_set(target)
            self.select()
        self.status.set(f"{total} cards · {'Unsaved project changes' if self.project.dirty else 'Project saved'} · Apply does not save; Undo and Restore are available.")

    def select(self, _=None):
        selection = self.tree.selection()
        if not selection:
            return
        self.selected_new = selection[0].startswith("new")
        self.selected = int(selection[0][3:] if self.selected_new else selection[0])
        record = self.current_row()
        values = cards.values(record)
        self.title.set(f"{self.selected} · {cards.name(record)}" + (
            f" (new card, based on #{self.new_cards[self.selected]['base']}: its model and effects)" if self.selected_new else ""))
        self.cost.set(str(values["cost"]))
        self.stock_names = cards.names(record)
        for key, text in self.stock_names.items():
            self.names[key].set(text)
        for key in self.modes:
            mode, number = divmod(values[key], 1000)
            self.modes[key].set(MODES[mode])
            self.numbers[key].set(str(number))
        self.usable_text.set(cards.class_limit_text(cards.usable(record), self.card_names()) if record[0x44] == 2 else
                             "Anyone (class limits are for item cards)")
        uistate.sync(self.window)

    def card_names(self):
        return {int.from_bytes(r[:4], "big"): cards.name(r) for r in self.rows}

    def edit_class_limits(self):
        """Edit Class Limits…: which story characters may use the selected item card (record +0x92, cards.CLASS_LIMITS):
        by class (Hunters / Rangers / Forces, any mix) or one of the game's character lists."""
        if self.selected is None or self.current_row()[0x44] != 2:
            return
        current = cards.usable(self.current_row())
        names = self.card_names()
        dialog = tk.Toplevel(self.window);dialog.title("Class limits")
        dialog.transient(self.window);dialog.resizable(False, False)
        body = ttk.Frame(dialog, padding=14);body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"Who can use {cards.name(self.current_row())}?", font=("TkDefaultFont", 10, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        mode = tk.StringVar(value="list" if current in cards.CHARACTER_LISTS else "class")
        classes = [tk.BooleanVar(value=current == 0 or any(code == current and i in group for group, code in cards.CLASS_SETS.items()))
                   for i in range(3)]
        ttk.Radiobutton(body, text="Story characters of these classes:", variable=mode, value="class").grid(row=1, column=0, columnspan=2, sticky="w", pady=(10, 2))
        for i, label in enumerate(("Hunters (HU)", "Rangers (RA)", "Forces (FO)")):
            ttk.Checkbutton(body, text=label, variable=classes[i]).grid(row=2 + i, column=0, sticky="w", padx=24)
        ttk.Label(body, foreground="#555", wraplength=380, text="All three = anyone. Classes are the story character's: "
                  "Hunters Orland, Sil'fer…; Rangers Kranz, Guykild…; Forces Ino'lis, Break….").grid(row=5, column=0, columnspan=2, sticky="w", padx=24)
        ttk.Radiobutton(body, text="Only the characters of one of the game's lists:", variable=mode, value="list").grid(row=6, column=0, columnspan=2, sticky="w", pady=(10, 2))
        lists = {code: cards.class_limit_text(code, names).split(": ", 1)[1] for code in sorted(cards.CHARACTER_LISTS)}
        labels = [f"{code}: {text}" for code, text in lists.items()]
        chosen_list = tk.StringVar(value=next((l for l in labels if l.startswith(f"{current}:")), labels[0]))
        ttk.Combobox(body, textvariable=chosen_list, values=labels, state="readonly", width=60).grid(row=7, column=0, columnspan=2, sticky="w", padx=24)
        ttk.Label(body, foreground="#555", wraplength=380, text="The lists are fixed in the game (item cards such as "
                  "Elysion or Madam's Umbrella use them); a new list cannot be made here.").grid(row=8, column=0, columnspan=2, sticky="w", padx=24)
        result = {}

        def ok():
            if mode.get() == "list":
                code = int(chosen_list.get().split(":", 1)[0])
            else:
                group = frozenset(i for i, var in enumerate(classes) if var.get())
                if not group:
                    messagebox.showerror("Class limits", "Tick at least one class.", parent=dialog);return
                code = cards.CLASS_SETS[group]
            result["code"] = code;dialog.destroy()

        buttons = ttk.Frame(body);buttons.grid(row=9, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="OK", command=ok).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="left")
        self.class_dialog = dialog;self.class_dialog_state = (mode, classes, chosen_list, ok)   # tests drive these
        dialog.grab_set();dialog.wait_window()
        if "code" not in result or result["code"] == current:
            return
        code = result["code"]
        if self.selected_new:   # a new card: its stats carry the class limit (new_cards.make_record -> cards.update)
            from . import new_cards
            card = dict(self.new_cards[self.selected]);card["stats"] = dict(card.get("stats") or {}, usable=code)
            self.action(lambda: new_cards.add(self.project, card))
        else:
            self.action(lambda: self.project.edit_card(self.asset_id, self.selected, {"usable": code}))
        self.status.set(f"{self.selected}: {cards.class_limit_text(code, names)} (Apply Card Changes is not needed; Save Project keeps it)")

    def action(self, callback):
        try:
            callback()
            self.changed()
            self.refresh()
        except Exception as error:
            messagebox.showerror("Cannot edit card", str(error), parent=self.window)

    def apply(self):
        if self.selected is None:
            return
        def edit():
            values = {"cost": int(self.cost.get())}
            values.update({key: int(self.modes[key].get().split(" ")[0])*1000 + int(self.numbers[key].get()) for key in self.modes})
            if self.selected_new:   # a new card: its wizard values (new_cards checks them like the stat editor does)
                from . import new_cards
                card = dict(self.new_cards[self.selected])
                # merged: the stats also hold what this form does not show (the class limit, Edit Class Limits…)
                card["stats"] = dict(card.get("stats") or {}, **values)
                for key, var in self.names.items():
                    text = var.get().strip()
                    if text:card[key] = text
                    elif key not in ("name_en", "short_en"):card.pop(key, None)
                new_cards.add(self.project, card)
                return
            values.update({key: var.get() for key, var in self.names.items() if var.get() != self.stock_names[key]})
            self.project.edit_card(self.asset_id, self.selected, values)
        self.action(edit)

    def restore(self):
        if self.selected is None:
            return
        if self.selected_new:   # a new card's stats back to its base card's (names and the rest stay)
            from . import new_cards
            card = dict(self.new_cards[self.selected]);card.pop("stats", None)
            self.action(lambda: new_cards.add(self.project, card))
            return
        self.action(lambda: self.project.restore_card(self.asset_id, self.selected))

    def edit_effects(self):
        if self.selected is not None:   # stock and new cards (new cards keep their edits in caelum_new_cards.json)
            from .effect_editor import EffectEditor
            self.effect_editor = EffectEditor(self.window, self.project, self.asset_id, self.selected,
                                              lambda: (self.changed(), self.refresh()), new=self.selected_new)

    def undo(self):
        self.action(self.project.undo)

    def redo(self):
        self.action(self.project.redo)

    def save(self):
        self.action(self.project.save)
