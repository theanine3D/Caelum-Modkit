"""AI personality parameter editor; recipe references stay read-only."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox
from .table_sort import SortableTreeview
from . import ai_parameters as ai, map_ai, uistate


class AIEditor:
    noun = "personality records"

    def __init__(self, root, project, asset_id, changed):
        self.project, self.asset_id, self.changed = project, asset_id, changed
        self.setup()
        self.selected = self.weight_id = None
        self.window = w = tk.Toplevel(root)
        w.title(self.heading())
        w.geometry("1150x690");w.minsize(1060, 640);w.transient(root);w.grab_set()
        w.columnconfigure(0, weight=1);w.columnconfigure(1, weight=3);w.rowconfigure(1, weight=1)
        top = ttk.Frame(w, padding=10);top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(top, text="Find personality / index:").pack(side="left")
        self.query = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.query, width=24);entry.pack(side="left", padx=6)
        entry.bind("<Return>", lambda _: self.refresh())
        for title, action in (("Filter", self.refresh), ("Undo", lambda: self.action(project.undo)),
                              ("Redo", lambda: self.action(project.redo)), ("Save Project", lambda: self.action(project.save))):
            ttk.Button(top, text=title, command=action).pack(side="left", padx=4)
        left = ttk.Frame(w);left.grid(row=1, column=0, sticky="nsew", padx=10)
        self.tree = SortableTreeview(left, columns=("faction",), selectmode="browse")
        self.tree.heading("#0", text="Index · name");self.tree.column("#0", width=210)
        self.tree.heading("faction", text="Faction");self.tree.column("faction", width=80)
        bar = ttk.Scrollbar(left, command=self.tree.yview);bar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=bar.set);self.tree.pack(fill="both", expand=True)
        add_scrollbars(self.tree, vertical=bar)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        right = ttk.Frame(w, padding=10);right.grid(row=1, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1);right.rowconfigure(1, weight=1)
        self.title = tk.StringVar(value="Select an AI parameter set")
        ttk.Label(right, textvariable=self.title).grid(row=0, column=0, sticky="w")
        listing = ttk.Frame(right);listing.grid(row=1, column=0, sticky="nsew", pady=8)
        self.weights = SortableTreeview(listing, columns=("current", "stock", "role"), selectmode="browse", height=14)
        self.weights.heading("#0", text="ID");self.weights.column("#0", width=60)
        for name, width in (("current",75),("stock",75),("role",360)):
            self.weights.heading(name, text=name.title());self.weights.column(name,width=width)
        scroll = ttk.Scrollbar(listing, command=self.weights.yview);scroll.pack(side="right", fill="y")
        self.weights.configure(yscrollcommand=scroll.set);self.weights.pack(fill="both",expand=True)
        add_scrollbars(self.weights, vertical=scroll)
        self.weights.bind("<<TreeviewSelect>>", self.select_weight)
        form = ttk.Frame(right);form.grid(row=2,column=0,sticky="ew")
        self.value = tk.StringVar()
        ttk.Label(form,text="Signed value:").pack(side="left")
        ttk.Entry(form,textvariable=self.value,width=10).pack(side="left",padx=5)
        self.apply_button=ttk.Button(form,text="Apply Parameter",command=self.apply);self.apply_button.pack(side="left",padx=5)
        self.restore_button=ttk.Button(form,text="Restore Parameter",command=self.restore_weight);self.restore_button.pack(side="left",padx=5)
        bottom=ttk.Frame(right);bottom.grid(row=3,column=0,sticky="ew",pady=8)
        ttk.Button(bottom,text="Restore Personality",command=self.restore_record).pack(side="left",padx=5)
        ttk.Button(bottom,text="Close",command=w.destroy).pack(side="left",padx=5)
        ttk.Label(right,text="Values: -32768..32767. Role depends on faction and parameter ID.\n"
                  "Roll parameters use percent units: 100 or more always passes, negative never passes, before bonuses.\n"
                  "Combo recipe references, record names/order and faction links are read-only.\n"
                  "These values tune existing AI behavior; they do not assign an opponent a new personality.",
                  wraplength=690).grid(row=4,column=0,sticky="w",pady=8)
        self.status=tk.StringVar()
        ttk.Label(w,textvariable=self.status,padding=10,wraplength=1100).grid(row=2,column=0,columnspan=2,sticky="w")
        self.refresh()
        stock_rows = self.stock_rows()
        uistate.track(w, {**uistate.project_rules(project),
                          "Restore Personality": lambda: self.selected is not None and self.rows[self.selected]["weights"] != stock_rows[self.selected]["weights"]})

    # data hooks: AIPrm.dat personalities; MapAIEditor overrides them for a map's embedded tables
    def setup(self):
        self.stock = self.project.ai_baseline(self.asset_id)

    def heading(self):
        return "Battle AI personalities · Caelum Modkit"

    def stock_rows(self):
        return {row["index"]: row for row in ai.records(self.stock)}

    def current_rows(self):
        return {row["index"]: row for row in ai.records(self.project.ai_bytes(self.asset_id))}

    def store(self, index, ident, value):
        self.project.edit_ai(self.asset_id, index, {ident: value})

    def unstore(self, index, ident=None):
        self.project.restore_ai(self.asset_id, index, ident)

    def describe(self, row):
        return f"{row['index']} · {row['name']} · {ai.FACTIONS[row['faction']]} · offset 0x{row['offset']:04X}"

    def refresh(self):
        self.rows=self.current_rows();original=self.stock_rows()
        selected, weight=self.selected,self.weight_id
        self.tree.delete(*self.tree.get_children())
        query=self.query.get().casefold()
        for row,stock in ((self.rows[k],original[k]) for k in self.rows):
            if query not in f"{row['index']} {row['name']} {ai.FACTIONS[row['faction']]}".casefold():continue
            self.tree.insert("","end",iid=str(row["index"]),text=f"{row['index']} · {row['name']}"+(" *" if row['weights']!=stock['weights'] else ""),values=(ai.FACTIONS[row['faction']],))
        self.selected=self.weight_id=None;self.weights.delete(*self.weights.get_children())
        self.title.set("Select an AI parameter set");self.value.set("")
        self.apply_button.state(["disabled"]);self.restore_button.state(["disabled"])
        if selected is not None and self.tree.exists(str(selected)):
            self.tree.selection_set(str(selected));self.select()
            if weight is not None and self.weights.exists(str(weight)):
                self.weights.selection_set(str(weight));self.select_weight()
        self.status.set(f"{len(self.tree.get_children())} {self.noun} · {'Unsaved project changes' if self.project.dirty else 'Project saved'} · Apply does not save; Undo and Restore are available.")

    def select(self,_=None):
        chosen=self.tree.selection()
        if not chosen:return
        self.selected=int(chosen[0]);row=self.rows[self.selected];stock=self.stock_rows()[self.selected]
        self.title.set(self.describe(row))
        self.weight_id=None;self.weights.delete(*self.weights.get_children());self.value.set("")
        self.apply_button.state(["disabled"]);self.restore_button.state(["disabled"])
        for ident,(value,original) in enumerate(zip(row['weights'],stock['weights'])):
            self.weights.insert("","end",iid=str(ident),text=f"0x{ident:02X}"+(" *" if value!=original else ""),values=(value,original,ai.role(row['faction'],ident)))

    def select_weight(self,_=None):
        chosen=self.weights.selection()
        if self.selected is None or not chosen:return
        self.weight_id=int(chosen[0]);row=self.rows[self.selected]
        self.value.set(str(row['weights'][self.weight_id]))
        state="!disabled" if self.weight_id<ai.recipe_start(row['faction']) else "disabled"
        self.apply_button.state([state]);self.restore_button.state([state])

    def action(self, callback):
        try:callback();self.changed();self.refresh()
        except Exception as error:messagebox.showerror("Cannot edit AI parameters",str(error),parent=self.window)

    def apply(self):
        if self.selected is not None and self.weight_id is not None:
            self.action(lambda:self.store(self.selected,self.weight_id,int(self.value.get())))

    def restore_weight(self):
        if self.selected is not None and self.weight_id is not None:
            self.action(lambda:self.unstore(self.selected,self.weight_id))

    def restore_record(self):
        if self.selected is not None:self.action(lambda:self.unstore(self.selected))


class MapAIEditor(AIEditor):
    """A battle map's embedded AI weight tables (one per CPU group that has one; map_ai.py)."""
    noun = "embedded tables"

    def setup(self):
        self.stock = self.project.map_baseline(self.asset_id)
        if not map_ai.tables(self.stock):
            raise ValueError("This map has no embedded AI tables")

    def heading(self):
        return "Map AI tables · " + self.project.report["assets"][self.asset_id]["name"]

    @staticmethod
    def rows_of(data):
        return {t["group"]: {**t, "index": t["group"], "name": f"CPU group {t['group'] + 1}: {t['name']}"
                             + ("" if t["selected"] else " (not selected by its deck)")} for t in map_ai.tables(data)}

    def stock_rows(self):
        return self.rows_of(self.stock)

    def current_rows(self):
        return self.rows_of(self.project.map_bytes(self.asset_id))

    def store(self, index, ident, value):
        self.project.edit_map_ai(self.asset_id, index, {ident: value})

    def unstore(self, index, ident=None):
        self.project.restore_map_ai(self.asset_id, index, ident)

    def describe(self, row):
        return f"{row['name']} · {ai.FACTIONS[row['faction']]} · map offset 0x{row['offset']:04X}"
