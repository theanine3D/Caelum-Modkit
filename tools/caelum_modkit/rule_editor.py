"""Map-specific battle rules; project history and immutable stock are shared."""
import tkinter as tk
from tkinter import ttk, messagebox
from . import battle_rules as rules, uistate


class RuleEditor:
    def __init__(self, root, project, asset_id, changed):
        stock = project.map_baseline(asset_id)
        project.map_pair(asset_id)
        if not rules.available(stock):
            raise ValueError("Invalid map rule resource size")
        self.project, self.asset_id, self.changed = project, asset_id, changed
        self.window = w = tk.Toplevel(root)
        w.title("Battle rules · map overrides" + (" (stock: all inherited)" if rules.all_inherit(stock) else ""))
        w.transient(root);w.grab_set()
        self.values, self.stock_labels = {}, {}
        body = ttk.Frame(w, padding=12);body.pack(fill="both", expand=True)
        for col, title in enumerate(("Rule", "Current", "Stock", "Meaning / range")):
            ttk.Label(body, text=title).grid(row=0,column=col,sticky="w",padx=6,pady=4)
        for row, (field, (label, maximum, hint)) in enumerate(rules.FIELDS.items(), 1):
            ttk.Label(body,text=label).grid(row=row,column=0,sticky="w",padx=6,pady=3)
            variable = self.values[field] = tk.StringVar()
            ttk.Combobox(body,textvariable=variable,values=["Inherit"]+list(range(maximum+1)),state="readonly",width=10).grid(row=row,column=1,padx=6)
            stock_label = self.stock_labels[field] = tk.StringVar()
            ttk.Label(body,textvariable=stock_label,width=10).grid(row=row,column=2,padx=6)
            ttk.Label(body,text=hint).grid(row=row,column=3,sticky="w",padx=6)
        ttk.Label(body,text="Inherit uses the game's current defaults. Explicit values also constrain the in-game rule menu.\n"
                  "If one die bound inherits, check the resulting bounds in game. Dialogue and reserved bytes are preserved.\n"
                  "Apply changes the project without saving. Undo/Redo share history with the other editors.").grid(row=14,column=0,columnspan=4,sticky="w",pady=12)
        buttons=ttk.Frame(body);buttons.grid(row=15,column=0,columnspan=4,sticky="w")
        for title, callback in (("Apply",self.apply),("Restore Rules",lambda:self.action(lambda:project.restore_map_rules(asset_id))),
                                ("Undo",lambda:self.action(project.undo)),("Redo",lambda:self.action(project.redo)),
                                ("Save Project",lambda:self.action(project.save)),("Close",self.close)):
            ttk.Button(buttons,text=title,command=callback).pack(side="left",padx=4)
        self.status=tk.StringVar();ttk.Label(body,textvariable=self.status).grid(row=16,column=0,columnspan=4,sticky="w",pady=8)
        w.protocol("WM_DELETE_WINDOW",self.close)
        self.refresh()
        uistate.track(w, {**uistate.project_rules(project), "Restore Rules": lambda: self.restorable})

    def close(self):
        self.window.grab_release();self.window.destroy()

    def refresh(self):
        stock=self.project.map_baseline(self.asset_id);current=self.project.map_bytes(self.asset_id)
        for field, variable in self.values.items():
            value=current[rules.OFFSET+field];original=stock[rules.OFFSET+field]
            variable.set("Inherit" if value==255 else str(value))
            self.stock_labels[field].set("Inherit" if original==255 else str(original))
        self.restorable = current[rules.OFFSET:rules.OFFSET+rules.SIZE] != stock[rules.OFFSET:rules.OFFSET+rules.SIZE]
        self.status.set("Unsaved project changes" if self.project.dirty else "Project saved")

    def action(self,callback):
        try:
            callback();self.changed();self.refresh()
        except Exception as error:
            messagebox.showerror("Cannot edit rules",str(error),parent=self.window)

    def apply(self):
        self.action(lambda:self.project.edit_map_rules(self.asset_id,{f:255 if v.get()=="Inherit" else int(v.get()) for f,v in self.values.items()}))
