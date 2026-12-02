"""Existing battle grids; each change also updates the paired map index."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox
from . import battle_maps as maps, battle_rules, map_ai, map_starts, map_spawns, opponents, uistate


class MapEditor:
    def __init__(self, root, project, asset_id, changed):
        self.project, self.changed = project, changed
        self.download = project.download_map(asset_id)
        if self.download is not None:   # a download quest (download_quests.py): this one map, no selection index
            from . import download_quests as dq
            self.lang, self.index_id = self.download, None
            data = project.map_bytes(asset_id);number = dq.number(data)
            self.entries = {number: {"strings": [data[0x1DF0:0x1E04].split(b"\0")[0]]}}
            self.assets = {number: asset_id}
            self.selected = number
        else:
            spec = maps.kind(project.report["assets"][asset_id])
            self.lang = spec[1]
            self.index_id = asset_id if spec[0] == "index" else project.map_asset(f"CardBattleMap/mapinf_{self.lang}.bin")
            index = project.map_bytes(self.index_id)
            self.entries = maps.index_info(index)
            if spec[0] == "map" and spec[2] not in self.entries:
                raise ValueError("This map is not registered in the language index; editing it is not supported")
            self.assets = {n: project.map_asset(f"CardBattleMap/m{n:06d}p_{self.lang}.bin") for n in self.entries}
            self.selected = spec[2] if spec[0] == "map" else None
        self.cell = None
        self.window = w = tk.Toplevel(root)
        w.title(f"Battle map grids · language {self.lang.upper()}")
        w.geometry("1180x780");w.minsize(1080, 720);w.transient(root);w.grab_set()
        w.columnconfigure(0, weight=1);w.columnconfigure(1, weight=3);w.rowconfigure(1, weight=1)
        top = ttk.Frame(w, padding=10);top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(top, text="Find map ID/name:").pack(side="left")
        self.query = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.query, width=24);entry.pack(side="left", padx=5)
        entry.bind("<Return>", lambda _: self.refresh())
        for title, action in (("Filter", self.refresh), ("Undo", lambda:self.action(project.undo)),
                              ("Redo", lambda:self.action(project.redo)), ("Save Project", lambda:self.action(project.save))):
            ttk.Button(top, text=title, command=action).pack(side="left", padx=4)
        left = ttk.Frame(w);left.grid(row=1, column=0, sticky="nsew", padx=10)
        self.tree = ttk.Treeview(left, selectmode="browse", show="tree")
        self.tree.column("#0", width=280)
        bar = ttk.Scrollbar(left, command=self.tree.yview);bar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=bar.set);self.tree.pack(fill="both", expand=True)
        add_scrollbars(self.tree, vertical=bar)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        right = ttk.Frame(w,padding=10);right.grid(row=1,column=1,sticky="nsew")
        right.columnconfigure(0,weight=1);right.rowconfigure(1,weight=1)
        self.title=tk.StringVar(value="Select a map")
        ttk.Label(right,textvariable=self.title).grid(row=0,column=0,sticky="w")
        self.canvas=tk.Canvas(right,width=550,height=500,background="#17222e",highlightthickness=0)
        self.canvas.grid(row=1,column=0,sticky="nsew",pady=8)
        self.canvas.bind("<Configure>",lambda _:self.draw());self.canvas.bind("<Button-1>",self.click)
        self.cell_label=tk.StringVar(value="Select a cell")
        ttk.Label(right,textvariable=self.cell_label).grid(row=2,column=0,sticky="w")
        # The buttons wrap to the window's width (uistate.flow), so none is cut off at any size or interface language.
        buttons=ttk.Frame(right);buttons.grid(row=3,column=0,sticky="ew",pady=7)
        self.floor=ttk.Button(buttons,text="Set Floor",command=lambda:self.apply(1))
        self.block=ttk.Button(buttons,text="Set Blocked",command=lambda:self.apply(0))
        self.restore_cell=ttk.Button(buttons,text="Restore Cell",command=self.restore_selected_cell)
        ttk.Button(buttons,text="Restore Map",command=self.restore)
        self.rules_button=ttk.Button(buttons,text="Edit Rules…",command=self.edit_rules)
        ttk.Button(buttons,text="Edit Opponents…",command=self.edit_opponents)
        ttk.Button(buttons,text="Edit Map AI…",command=self.edit_map_ai)
        ttk.Button(buttons,text="Edit Dialogue…",command=self.edit_dialogue)
        ttk.Button(buttons,text="Rewards and Characters…",command=self.edit_rewards)
        ttk.Button(buttons,text="Close",command=w.destroy)
        self.button_row=buttons;uistate.flow(buttons)
        spotbar=ttk.Frame(right);spotbar.grid(row=5,column=0,sticky="ew",pady=4)
        ttk.Label(spotbar,text="Warp / random spots:").grid(row=0,column=0,sticky="w")
        self.spot=tk.StringVar();self.spot_combo=ttk.Combobox(spotbar,textvariable=self.spot,state="readonly",width=26)
        self.spot_combo.grid(row=0,column=1,padx=4)
        self.add_spot=ttk.Button(spotbar,text="Add Spot Here",command=self.place_spot);self.add_spot.grid(row=0,column=2,padx=4)
        self.remove_spot=ttk.Button(spotbar,text="Remove Spot",command=self.clear_spot);self.remove_spot.grid(row=0,column=3,padx=4)
        self.pick_spot=ttk.Button(spotbar,text="Pick Up Spot",command=self.pick_up);self.pick_spot.grid(row=1,column=1,padx=4,pady=4)
        self.drop_spot=ttk.Button(spotbar,text="Drop Spot Here",command=self.drop);self.drop_spot.grid(row=1,column=2,padx=4,pady=4)
        ttk.Button(spotbar,text="Restore Spots",command=self.restore_spots).grid(row=1,column=3,padx=4,pady=4)
        self.carried=None
        spawnbar=ttk.Frame(right);spawnbar.grid(row=6,column=0,sticky="ew",pady=4)
        ttk.Label(spawnbar,text="Initial start tiles:").pack(side="left")
        self.pick_spawn=ttk.Button(spawnbar,text="Pick Up Start",command=self.pick_up_spawn);self.pick_spawn.pack(side="left",padx=4)
        self.drop_spawn=ttk.Button(spawnbar,text="Move Start Here",command=self.drop_spawn_here);self.drop_spawn.pack(side="left",padx=4)
        ttk.Button(spawnbar,text="Restore Starts",command=self.restore_spawns).pack(side="left",padx=4)
        self.spawn_carried=None
        ttk.Label(right,text="Blue: ordinary floor. Dark: blocked. Gold: special tile. S: initial start marker; W: paired warp group; R: random spot group.\n"
                  "Pick up a unique start marker and move it to an empty interior floor cell. Facing and team assignments stay fixed. Start moves update the map and selection index together.\n"
                  "Warp/random spots change the map file only; keep 1-2 warp points or 1-8 random spots per existing group.\n"
                  "Only interior ordinary cells without placement codes can change. Each edit updates this language's map and selection index together.\n"
                  "Dimensions, other special tiles, cameras and other languages stay unchanged (dialogue: Edit Dialogue…).\n"
                  "This edits the battle grid; it does not reshape the 3D scene. Test changed routes in battle."
                  + ("\nDownload quest: no selection index; grid, start, spot, rule, opponent and AI edits reach every language file "
                     "of this quest (the server needs them equal); names and dialogue stay per language. Restore Map returns to "
                     "the map as New Quest made it." if self.download is not None else ""),wraplength=760).grid(row=4,column=0,sticky="w",pady=6)
        self.status=tk.StringVar()
        ttk.Label(w,textvariable=self.status,padding=10,wraplength=1120).grid(row=2,column=0,columnspan=2,sticky="w")
        self.data=self.stock=None
        self.refresh()
        uistate.track(w, {**uistate.project_rules(project),
                          "Restore Map": lambda: self.selected is not None and str(self.assets[self.selected]) in project.edits,
                          "Edit Rules…": lambda: self.stock is not None and battle_rules.available(self.stock),
                          "Edit Opponents…": lambda: self.stock is not None and any(r["editable"] for r in opponents.slots(self.stock)),
                          "Edit Map AI…": lambda: self.stock is not None and bool(map_ai.tables(self.stock))})

    def refresh(self):
        selected=self.selected
        self.tree.delete(*self.tree.get_children())
        query=self.query.get().casefold()
        for number,row in self.entries.items():
            name=row['strings'][0].decode('shift_jis' if self.lang=='j' else 'latin-1','replace')
            if query not in f"{number} {name}".casefold():continue
            marker=" *" if str(self.assets[number]) in self.project.edits else ""
            self.tree.insert("","end",iid=str(number),text=f"{number} · {name}{marker}")
        self.selected=None;self.data=self.stock=None
        if selected is not None and self.tree.exists(str(selected)):
            self.tree.selection_set(str(selected));self.select()
        else:self.title.set("Select a map");self.draw()
        self.status.set(f"{len(self.tree.get_children())} maps · {'Unsaved project changes' if self.project.dirty else 'Project saved'} · Apply does not save. Map/index edits share one undo checkpoint.")

    def select(self,_=None):
        chosen=self.tree.selection()
        if not chosen:return
        number=int(chosen[0])
        try:
            asset=self.assets[number]
            _,self.data,_=self.project.map_pair(asset)
            self.stock=self.project.map_baseline(asset);self.selected=number
            info=maps.map_info(self.data)
            self.title.set(f"Map {number} · {info['width']} × {info['height']} · stage {info['stage']} (read-only) · language {self.lang.upper()}")
            self.spot_labels={map_starts.label(c):c for c in map_starts.codes(self.stock)}
            self.spot_combo.configure(values=list(self.spot_labels));self.spot.set(next(iter(self.spot_labels),""));self.carried=None;self.spawn_carried=None
            self.draw()
        except Exception as error:
            self.selected=None;self.data=self.stock=None;self.title.set("Select a map");self.draw()
            messagebox.showerror("Cannot open map",str(error),parent=self.window)

    def draw(self):
        self.canvas.delete("all")
        for button in (self.floor,self.block,self.restore_cell,self.add_spot,self.remove_spot,self.pick_spot,self.drop_spot,self.pick_spawn,self.drop_spawn):button.state(["disabled"])
        if self.data is None:
            self.cell_label.set("Select a map and a cell");return
        info=maps.map_info(self.data);w,h=info['width'],info['height']
        spawn_markers=map_spawns.markers(self.stock)
        self.cell_label.set("Select an ordinary cell")
        width,height=self.canvas.winfo_width(),self.canvas.winfo_height()   # the real canvas size (a small window shrinks the cells, nothing is cut off)
        self.scale=max(8,min((width if width>1 else 550)-48,(height if height>1 else 500)-48)//max(w,h))
        for y in range(h):
            for x in range(w):
                value=self.data[maps.GRID+y*16+x]
                protected=not maps.editable(self.stock,x,y)
                color="#9f7a36" if value>1 else "#3d6f95" if value==1 else "#26313d"
                outline="#f2ed92" if self.cell==(x,y) else "#15202b"
                xx,yy=24+x*self.scale,24+y*self.scale
                self.canvas.create_rectangle(xx,yy,xx+self.scale,yy+self.scale,fill=color,outline=outline,width=3 if self.cell==(x,y) else 1)
                code=self.data[map_starts.PLACEMENT+y*16+x]
                tag=(f"W{code-0x30}" if code&0xF0==0x30 else f"R{code-0x40}") if map_starts.movable(code) else ""
                if value in spawn_markers:tag=f"S{value}"
                if self.scale>=22:self.canvas.create_text(xx+self.scale/2,yy+self.scale/2,text=tag or (str(value)+(":" if protected else "")),fill="#ffe08a" if tag else "#ffffff")
        if self.cell:
            x,y=self.cell
            if 0<=x<w and 0<=y<h:
                value=self.data[maps.GRID+y*16+x];editable=maps.editable(self.stock,x,y)
                self.cell_label.set(f"Cell ({x}, {y}) · tile {value} · "+("editable" if editable else "protected border/start/special/placement"))
                if editable:
                    for button in (self.floor,self.block,self.restore_cell):button.state(["!disabled"])
                code=self.data[map_starts.PLACEMENT+y*16+x]
                if map_starts.movable(code):
                    self.cell_label.set(self.cell_label.get()+f" · {map_starts.label(code)}")
                    for button in (self.remove_spot,self.pick_spot):button.state(["!disabled"])
                elif code==0 and value==1:
                    self.add_spot.state(["!disabled"])
                    if self.carried:self.drop_spot.state(["!disabled"])
                if self.carried:self.cell_label.set(self.cell_label.get()+f" · carrying {map_starts.label(self.carried[0])}")
                if value in spawn_markers:
                    facing=spawn_markers[value]
                    self.cell_label.set(self.cell_label.get()+f" · initial start marker {value}, facing codes {','.join(map(str,facing))}")
                    self.pick_spawn.state(["!disabled"])
                if self.spawn_carried is not None:
                    self.cell_label.set(self.cell_label.get()+f" · carrying start marker {self.spawn_carried}")
                    if code==0 and value==1 and 1<=x<w-1 and 1<=y<h-1:self.drop_spawn.state(["!disabled"])

    def pick_up_spawn(self):
        if self.data is not None and self.cell:
            x,y=self.cell;marker=self.data[maps.GRID+y*16+x]
            if marker in map_spawns.markers(self.stock):self.spawn_carried=marker;self.carried=None;self.draw()

    def drop_spawn_here(self):
        if self.selected is not None and self.cell and self.spawn_carried is not None:
            self.action(lambda:self.project.move_map_spawn(self.assets[self.selected],self.spawn_carried,self.cell))

    def restore_spawns(self):
        if self.selected is not None:self.action(lambda:self.project.restore_map_spawns(self.assets[self.selected]))

    def click(self,event):
        if self.data is None:return
        x,y=(event.x-24)//self.scale,(event.y-24)//self.scale
        info=maps.map_info(self.data)
        if 0<=x<info['width'] and 0<=y<info['height']:self.cell=(x,y);self.draw()

    def action(self,callback):
        try:callback();self.changed();self.refresh()
        except Exception as error:messagebox.showerror("Cannot edit map",str(error),parent=self.window)

    def apply(self,value):
        if self.selected is not None and self.cell:
            self.action(lambda:self.project.edit_map_tile(self.assets[self.selected],*self.cell,value))

    def restore_selected_cell(self):
        if self.stock is not None and self.cell:
            x,y=self.cell;self.apply(self.stock[maps.GRID+y*16+x])

    def restore(self):
        if self.selected is not None:self.action(lambda:self.project.restore_map(self.assets[self.selected]))

    def place_spot(self):
        if self.selected is not None and self.cell and self.spot.get() in self.spot_labels:
            self.action(lambda:self.project.edit_map_spot(self.assets[self.selected],*self.cell,self.spot_labels[self.spot.get()]))

    def clear_spot(self):
        if self.selected is not None and self.cell:
            self.action(lambda:self.project.edit_map_spot(self.assets[self.selected],*self.cell,0))

    def pick_up(self):
        if self.data is not None and self.cell:
            code=self.data[map_starts.PLACEMENT+self.cell[1]*16+self.cell[0]]
            if map_starts.movable(code):self.carried=(code,self.cell);self.spawn_carried=None;self.draw()

    def drop(self):
        if self.selected is not None and self.cell and self.carried:
            code,source=self.carried;target=self.cell;self.carried=None
            self.action(lambda:self.project.move_map_spot(self.assets[self.selected],code,source,target))

    def restore_spots(self):
        if self.selected is not None:self.action(lambda:self.project.restore_map_spots(self.assets[self.selected]))

    def edit_rules(self):
        if self.selected is None:return
        from .rule_editor import RuleEditor
        try:
            editor=RuleEditor(self.window,self.project,self.assets[self.selected],lambda:(self.changed(),self.refresh()))
            self.window.wait_window(editor.window)
            self.window.grab_set()
        except Exception as error:messagebox.showerror("Cannot open rules",str(error),parent=self.window)

    def edit_map_ai(self):
        if self.selected is None:return
        from .ai_editor import MapAIEditor
        try:
            editor=MapAIEditor(self.window,self.project,self.assets[self.selected],lambda:(self.changed(),self.refresh()))
            self.window.wait_window(editor.window)
            self.window.grab_set()
        except Exception as error:messagebox.showerror("Cannot open map AI",str(error),parent=self.window)

    def edit_dialogue(self):
        if self.selected is None:return
        from .dialogue_editor import DialogueEditor
        try:
            editor=DialogueEditor(self.window,self.project,self.assets[self.selected],lambda:(self.changed(),self.refresh()))
            self.window.wait_window(editor.window)
            self.window.grab_set()
        except Exception as error:messagebox.showerror("Cannot open dialogue",str(error),parent=self.window)

    def edit_rewards(self):
        if self.selected is None:return
        from .rewards_editor import RewardsEditor
        try:
            editor=RewardsEditor(self.window,self.project,self.assets[self.selected],lambda:(self.changed(),self.refresh()))
            self.window.wait_window(editor.window)
            self.window.grab_set()
        except Exception as error:messagebox.showerror("Cannot open rewards",str(error),parent=self.window)

    def edit_opponents(self):
        if self.selected is None:return
        from .opponent_editor import OpponentEditor
        try:
            editor=OpponentEditor(self.window,self.project,self.assets[self.selected],lambda:(self.changed(),self.refresh()))
            self.window.wait_window(editor.window)
            self.window.grab_set()
        except Exception as error:messagebox.showerror("Cannot open opponents",str(error),parent=self.window)
