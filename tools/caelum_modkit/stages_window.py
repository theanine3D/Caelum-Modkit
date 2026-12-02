"""Stages window (Scenes tab > Stages…): every battle stage with its scene, light, fog, music, camera, stage props and
the battles (maps) fought on it; a map can be moved to another stage. Data and rules: stages.py."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import stages
from .formats import FormatError

INTRO = ('A battle names a map; the map names a stage; the stage decides the scene (scenery, collision, sky) and the '
         'rest of the place: light and fog records, music, battle camera and stage props. Select a stage to see its '
         'battles. Moving a map changes only its stage, in every language, as one Undo step.')


class StagesWindow:
    def __init__(self, root, report, project=None, open_asset=None, on_change=None):
        self.report, self.project, self.open_asset, self.on_change = report, project, open_asset, on_change
        self.window = window = tk.Toplevel(root)
        window.title('Stages')
        from . import uistate
        uistate.center(window, 1180, 720, (900, 560));window.minsize(900, 560)
        window.columnconfigure(0, weight=1);window.rowconfigure(1, weight=3);window.rowconfigure(4, weight=2)
        ttk.Label(window, text=INTRO, wraplength=1120, justify='left', padding=(12, 10, 12, 4)).grid(row=0, column=0, sticky='ew')
        columns = (('stage', 'Stage', 45), ('location', 'Location', 165), ('scene', 'Scene files', 90),
                   ('state', 'Scene', 220), ('maps', 'Battles', 55), ('light', 'Light', 42), ('fog', 'Fog', 36),
                   ('music', 'Music', 90), ('camera', 'Camera', 115), ('props', 'Stage props', 275))
        frame = ttk.Frame(window, padding=(12, 0));frame.grid(row=1, column=0, sticky='nsew')
        frame.columnconfigure(0, weight=1);frame.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show='headings', selectmode='browse', height=19)
        for key, text, width in columns:
            self.tree.heading(key, text=text);self.tree.column(key, width=width, stretch=key in ('location', 'state', 'props'), anchor='w')
        bar = ttk.Scrollbar(frame, orient='vertical', command=self.tree.yview);self.tree.configure(yscrollcommand=bar.set)
        self.tree.grid(row=0, column=0, sticky='nsew');bar.grid(row=0, column=1, sticky='ns')
        add_scrollbars(self.tree, vertical=bar)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.show_maps())
        tools = ttk.Frame(window, padding=(12, 6));tools.grid(row=2, column=0, sticky='ew')
        self.open_scene = ttk.Button(tools, text='Open scene', command=self.go_scene);self.open_scene.pack(side='left')
        self.heading = ttk.Label(window, padding=(12, 6, 12, 2), font=('TkDefaultFont', 10, 'bold'));self.heading.grid(row=3, column=0, sticky='w')
        lower = ttk.Frame(window, padding=(12, 0));lower.grid(row=4, column=0, sticky='nsew')
        lower.columnconfigure(0, weight=1);lower.rowconfigure(0, weight=1)
        self.maps = ttk.Treeview(lower, columns=('map', 'title', 'place', 'own'), show='headings', selectmode='browse', height=8)
        for key, text, width in (('map', 'Map', 70), ('title', 'Battle', 260), ('place', 'Location in the map', 200), ('own', 'Own stage', 260)):
            self.maps.heading(key, text=text);self.maps.column(key, width=width, stretch=key != 'map', anchor='w')
        bar = ttk.Scrollbar(lower, orient='vertical', command=self.maps.yview);self.maps.configure(yscrollcommand=bar.set)
        self.maps.grid(row=0, column=0, sticky='nsew');bar.grid(row=0, column=1, sticky='ns')
        add_scrollbars(self.maps, vertical=bar)
        self.maps.bind('<<TreeviewSelect>>', lambda e: self.update_buttons())
        actions = ttk.Frame(window, padding=(12, 6, 12, 10));actions.grid(row=5, column=0, sticky='ew')
        self.show_map = ttk.Button(actions, text='Show map', command=self.go_map);self.show_map.pack(side='left')
        ttk.Label(actions, text='Move to stage:').pack(side='left', padx=(18, 4))
        self.target = tk.StringVar()
        self.targets = ttk.Combobox(actions, textvariable=self.target, state='readonly', width=34);self.targets.pack(side='left')
        self.move = ttk.Button(actions, text='Move', command=self.move_selected);self.move.pack(side='left', padx=4)
        self.restore = ttk.Button(actions, text='Back to its own stage', command=self.restore_selected);self.restore.pack(side='left', padx=4)
        self.note = ttk.Label(actions, foreground='#555');self.note.pack(side='left', padx=12)
        ttk.Button(actions, text='Close', command=window.destroy).pack(side='right')
        self.refresh()

    # ---- data
    def refresh(self, keep=None):
        try:self.rows = stages.rows(self.report, self.project)
        except FormatError as error:
            messagebox.showerror('Stages', str(error), parent=self.window);self.rows = []
        selected = keep if keep is not None else self.selected_stage()
        self.tree.delete(*self.tree.get_children())
        for r in self.rows:
            self.tree.insert('', 'end', iid=str(r['stage']), values=(
                r['stage'], r['location'], r['scene'], r['state'], len(r['maps']), r['light'], r['fog'], r['music'],
                r['camera'], ', '.join(r['props']) or '-'))
        self.targets.configure(values=[self.label(r) for r in self.rows if r['usable']])
        self.tree.selection_set(str(selected if selected is not None else 0));self.tree.see(str(selected if selected is not None else 0))
        self.show_maps()

    @staticmethod
    def label(row):
        return f"{row['stage']} - {row['location']}"

    def selected_stage(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def row(self, stage):
        return next(r for r in self.rows if r['stage'] == stage)

    def selected_map(self):
        sel = self.maps.selection()
        return int(sel[0]) if sel else None

    def show_maps(self):
        stage = self.selected_stage()
        self.maps.delete(*self.maps.get_children())
        if stage is None or not self.rows:return
        row = self.row(stage)
        self.heading.configure(text=f"Battles on stage {stage} ({row['location']}): {len(row['maps'])}")
        for number, title, place, _, own in row['maps']:
            mine = 'this stage' if own == stage else f"{own} - {self.row(own)['location']} (moved here)"
            self.maps.insert('', 'end', iid=str(number), values=(f'm{number:06d}p', title, place, mine))
        self.update_buttons()

    def update_buttons(self):
        stage, number = self.selected_stage(), self.selected_map()
        row = self.row(stage) if stage is not None and self.rows else None
        self.open_scene.state(['!disabled'] if row and row['render'] and self.open_asset else ['disabled'])
        self.show_map.state(['!disabled'] if number is not None and self.open_asset else ['disabled'])
        can = self.project is not None and number is not None
        own = next((m[4] for m in row['maps'] if m[0] == number), None) if row and number is not None else None
        self.targets.state(['!disabled', 'readonly'] if can else ['disabled'])
        self.move.state(['!disabled'] if can else ['disabled'])
        self.restore.state(['!disabled'] if can and own is not None and own != stage else ['disabled'])
        self.note.configure(text='' if self.project is not None else 'Open or create a project to move maps.')

    # ---- actions
    def go_scene(self):
        row = self.row(self.selected_stage())
        if row['render'] and self.open_asset:self.open_asset(row['render']['id'])

    def go_map(self):
        number = self.selected_map()
        asset = next((a for a in self.report['assets'] if a['depth'] == 0 and a['name'] == f'CardBattleMap/m{number:06d}p_e.bin'), None)
        if asset and self.open_asset:self.open_asset(asset['id'])

    def changed(self, stage):
        self.refresh(keep=stage)
        if self.on_change:self.on_change()

    def move_selected(self):
        number = self.selected_map()
        if number is None or not self.target.get():
            messagebox.showinfo('Stages', 'Select a battle and the stage to move it to.', parent=self.window);return
        stage = int(self.target.get().split(' ', 1)[0])
        try:stages.move_map(self.project, number, stage)
        except FormatError as error:messagebox.showerror('Stages', str(error), parent=self.window);return
        self.changed(stage)
        if self.maps.exists(str(number)):self.maps.selection_set(str(number))

    def restore_selected(self):
        number = self.selected_map()
        if number is None:return
        try:stages.restore_map(self.project, number)
        except FormatError as error:messagebox.showerror('Stages', str(error), parent=self.window);return
        self.changed(self.selected_stage())
