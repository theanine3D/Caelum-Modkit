"""Main UI text (Text<Language>.pr2/.pr3) strings with visible, validated formatting tokens."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox
from .table_sort import SortableTreeview
from . import card_text, text_archive, uistate


class UiTextEditor:
    def __init__(self, root, project, asset_id, changed):
        self.project, self.asset_id, self.changed = project, asset_id, changed
        self.stock = self.load(stock=True)
        self.selected = None
        self.window = w = tk.Toplevel(root)
        w.title(self.heading())
        w.geometry("1120x700");w.minsize(980, 620)
        w.transient(root);w.grab_set()
        w.columnconfigure(0, weight=1);w.columnconfigure(1, weight=1);w.rowconfigure(1, weight=1)
        top = ttk.Frame(w, padding=10);top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(top, text="Find text or group:index").pack(side="left")
        self.query = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.query, width=34);entry.pack(side="left", padx=5)
        entry.bind("<Return>", lambda _: self.refresh())
        self.only_changed = tk.BooleanVar()
        ttk.Checkbutton(top, text="Changed only", variable=self.only_changed, command=self.refresh).pack(side="left", padx=6)
        for label, action in (("Filter", self.refresh), ("Undo", lambda: self.action(project.undo)),
                              ("Redo", lambda: self.action(project.redo)), ("Save Project", lambda: self.action(project.save))):
            ttk.Button(top, text=label, command=action).pack(side="left", padx=4)
        listing = ttk.Frame(w);listing.grid(row=1, column=0, sticky="nsew", padx=10)
        self.tree = SortableTreeview(listing, columns=("text",), selectmode="browse")
        self.tree.heading("#0", text="Group:index");self.tree.column("#0", width=95, stretch=False)
        self.tree.heading("text", text="Text");self.tree.column("text", width=420)
        scroll = ttk.Scrollbar(listing, command=self.tree.yview);scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set);self.tree.pack(fill="both", expand=True)
        add_scrollbars(self.tree, vertical=scroll)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        form = ttk.Frame(w, padding=10);form.grid(row=1, column=1, sticky="nsew")
        form.columnconfigure(0, weight=1);form.rowconfigure(3, weight=1)
        self.title = tk.StringVar(value="Select a string")
        ttk.Label(form, textvariable=self.title).grid(row=0, column=0, sticky="w")
        self.stock_text = tk.StringVar()
        ttk.Label(form, textvariable=self.stock_text, wraplength=500).grid(row=1, column=0, sticky="w", pady=4)
        ttk.Label(form, text="Formatting commands appear as \\tC6 etc. Keep them and all line breaks in order.\n"
                  "Each text run must fit its stock byte budget (some screens copy strings into fixed buffers).\n"
                  "Only characters already used in this language's text are allowed. Literal backslash: \\\\.",
                  wraplength=500).grid(row=2, column=0, sticky="w", pady=6)
        self.text = tk.Text(form, wrap="none", undo=True, font=("Consolas", 11), height=10, width=40)
        self.text.grid(row=3, column=0, sticky="nsew")
        from . import text_preview   # the string as the game draws it, updated while typing
        form.columnconfigure(1, weight=1)
        self.preview = text_preview.Preview(form);self.preview.grid(row=2, column=1, rowspan=2, sticky="nsew", padx=(8, 0))
        text_preview.attach(self.text, self.preview)
        buttons = ttk.Frame(form);buttons.grid(row=4, column=0, sticky="ew", pady=8)
        for title, action in (("Apply String", self.apply), ("Restore String", self.restore), ("Close", self.close)):
            ttk.Button(buttons, text=title, command=action).pack(side="left", padx=4)
        self.status = tk.StringVar()
        ttk.Label(w, textvariable=self.status, padding=10, wraplength=1000).grid(row=2, column=0, columnspan=2, sticky="w")
        w.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        chosen = lambda: self.selected is not None
        uistate.track(w, {**uistate.project_rules(project),
                          "Apply String": chosen,
                          "Restore String": lambda: chosen() and self.rows[self.selected] != self.stock[self.selected]})

    # data hooks: the main UI text archive; FixedTextEditor overrides them for TextDice / TextState
    def load(self, stock=False):
        s2, s3, c2, c3, self.lang = self.project.ui_text_bytes(self.asset_id)
        self.code = text_archive.code(self.lang)
        return text_archive.strings(s2, s3) if stock else text_archive.strings(c2, c3)

    def heading(self):
        return f"UI text · Text{self.lang}"

    def label(self, key):
        return f"{key[0]}:{key[1]}"

    def describe(self, key):
        return f"Text{self.lang} · group {key[0]} · index {key[1]}"

    def store(self, key, text):
        self.project.edit_ui_text(self.asset_id, key[0], key[1], text)

    def unstore(self, key):
        self.project.restore_ui_text(self.asset_id, key[0], key[1])

    def close(self):
        self.window.grab_release();self.window.destroy()

    def show(self, raw):
        try:
            return card_text.display(raw, self.code)
        except Exception:
            return raw.decode("latin-1").replace("\t", "\\t")

    def refresh(self):
        self.rows = self.load()
        selected = self.selected
        self.tree.delete(*self.tree.get_children())
        query = self.query.get().casefold();self.keys = {}
        for key in sorted(self.rows):
            raw = self.rows[key];changed = raw != self.stock[key]
            if self.only_changed.get() and not changed:continue
            label = self.label(key);shown = self.show(raw).replace("\n", " / ")
            if query and query not in f"{label} {shown}".casefold():continue
            self.keys[label] = key
            self.tree.insert("", "end", iid=label, text=label + (" *" if changed else ""), values=(shown,))
        self.selected = None;self.title.set("Select a string");self.stock_text.set("")
        self.text.delete("1.0", "end")
        if selected is not None and self.tree.exists(self.label(selected)):
            self.tree.selection_set(self.label(selected));self.select()
        edited = sum(self.rows[k] != self.stock[k] for k in self.rows)
        self.status.set(f"{len(self.tree.get_children())} of {len(self.rows)} strings shown · {edited} edited · "
                        f"{'Unsaved project changes' if self.project.dirty else 'Project saved'} · Apply does not save. Check edited screens in game.")

    def select(self, _=None):
        selection = self.tree.selection()
        if not selection:return
        self.selected = self.keys[selection[0]]
        self.title.set(self.describe(self.selected))
        self.stock_text.set("Stock: " + self.show(self.stock[self.selected]))
        self.text.delete("1.0", "end");self.text.insert("1.0", self.show(self.rows[self.selected]));self.text.edit_reset()

    def action(self, callback):
        try:
            callback();self.changed();self.refresh()
        except Exception as error:
            messagebox.showerror("Cannot edit UI text", str(error), parent=self.window)

    def apply(self):
        if self.selected is not None:
            key = self.selected;text = self.text.get("1.0", "end-1c")
            self.action(lambda: self.store(key, text))

    def restore(self):
        if self.selected is not None:
            key = self.selected
            self.action(lambda: self.unstore(key))


class FixedTextEditor(UiTextEditor):
    """TextDice<L>.bin (dice events: title / text) and TextState<L>.bin (status name / description)."""

    def load(self, stock=False):
        from . import dice_text
        base, current, self.which, self.code = self.project.fixed_text_bytes(self.asset_id)
        self.lang = self.code
        self.names = {key: label for key, label, _, _ in dice_text.fields(base, self.which)}
        return dice_text.strings(base if stock else current, self.which)

    def heading(self):
        return f"{'Dice event' if self.which == 'dice' else 'Status'} text · {card_text.LANGUAGES[self.code]}"

    def label(self, key):
        return f"{key[0]}.{key[1]}"

    def describe(self, key):
        return self.names[key]

    def store(self, key, text):
        self.project.edit_fixed_text(self.asset_id, key, text)

    def unstore(self, key):
        self.project.restore_fixed_text(self.asset_id, key)


class ShopTextEditor(UiTextEditor):
    """TextShop<Language>.rel strings (shop menus and clerk lines), listed by group:index."""

    def load(self, stock=False):
        from . import shop_text
        base, current, self.lang = self.project.shop_text_bytes(self.asset_id)
        self.code = text_archive.code(self.lang)
        return shop_text.strings(base if stock else current)

    def heading(self):
        return f"Shop text · TextShop{self.lang}"

    def describe(self, key):
        return f"TextShop{self.lang} · group {key[0]} · index {key[1]}"

    def store(self, key, text):
        self.project.edit_shop_text(self.asset_id, key, text)

    def unstore(self, key):
        self.project.restore_shop_text(self.asset_id, key)
