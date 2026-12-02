"""Chapter window: a story chapter descriptor (hero_NN.bin / dark_NN.bin) as readable sections — its files, the
battle maps offered at the Entry Counter, the story characters decks may use, and the battle outcomes
(which map, against whom, what winning does, which cutscene/chat files play). With a project open every part
is editable and Save to Project stores the descriptor as one Undo step."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import chapter_descriptor as cd
from .formats import FormatError


CITY_CHOICES = ('Normal: map_city00', 'Alternate: map_city02 (the city of Hunters chapters 17-18)')
STOCK_SCENE = 'Stock: the city above'


class ChapterWindow:
    def __init__(self, root, report, project, asset_id, on_change=lambda: None):
        from .scene_import import Reader
        self.report, self.project, self.asset_id, self.on_change = report, project, asset_id, on_change
        self.asset = report['assets'][asset_id]
        self.original = Reader(report, project).read(asset_id);self.d = cd.parse(self.original)
        self.window = window = tk.Toplevel(root)
        window.title('Chapter: ' + self.asset['name'])
        from . import uistate
        uistate.center(window, 1180, 760, (900, 560));window.minsize(900, 560)
        self.heading = tk.StringVar()
        ttk.Label(window, textvariable=self.heading, padding=(10, 8, 10, 2), font=('TkDefaultFont', 10, 'bold')).pack(anchor='w', fill='x')
        hint = ttk.Label(window, foreground='#555', padding=(10, 0, 10, 6), justify='left', text=(
            'The game reads this file when the chapter starts. Maps: offered at the Entry Counter while their flag 2000+map is set '
            '(the chapter script sets them). Characters: the story characters a deck may use (flag 6000+n). Battles: one row per '
            'outcome — the map, the opponent it applies to (ALL = any), what winning does (NEXT chapter, END of story, CHAIN to '
            'another battle) and the event or CPU chat files it plays. "Reward" is the value the flag gets when the chapter reward '
            'is granted. ' + ('Edit a row on the right and press Apply; Save to Project stores the file.' if project else 'Open a project to edit.')))
        hint.pack(anchor='w', fill='x')
        window.bind('<Configure>', lambda e: hint.configure(wraplength=max(300, window.winfo_width() - 30)) if e.widget is window else None, add='+')
        files = ttk.Frame(window, padding=(10, 0, 10, 6));files.pack(fill='x')
        self.file_vars = {}
        for col, (key, label) in enumerate((('script', 'Script'), ('objects', 'Object set'), ('npcs', 'NPC set'))):
            ttk.Label(files, text=label + ':', foreground='#555').grid(row=0, column=col * 2, sticky='e', padx=(0 if col == 0 else 12, 4))
            var = tk.StringVar(value=self.d[key]);self.file_vars[key] = var
            entry = ttk.Entry(files, textvariable=var, width=30);entry.grid(row=0, column=col * 2 + 1, sticky='w')
            if project is None:entry.state(['disabled'])
        # The story city's scene: Hunters chapters choose map_city00 or map_city02 (descriptor flag ALT_CITY); Arkz
        # chapters always load map_city01 (PSO3_Scenario_CreateChapterObject).
        self.hero = '/snr_hero_' in self.asset['name'].lower()
        ttk.Label(files, text='City:', foreground='#555').grid(row=1, column=0, sticky='e', padx=(0, 4), pady=(6, 0))
        self.city = tk.StringVar(value=CITY_CHOICES[1] if self.d['flags'] & cd.ALT_CITY else CITY_CHOICES[0])
        if self.hero:
            self.city_box = ttk.Combobox(files, textvariable=self.city, values=CITY_CHOICES, state='readonly', width=46)
            self.city_box.bind('<<ComboboxSelected>>', lambda _: self.apply_city());self.editable(self.city_box)
        else:
            self.city.set('map_city01 (Arkz chapters always use it)')
            self.city_box = ttk.Entry(files, textvariable=self.city, width=48, state='disabled')
        self.city_box.grid(row=1, column=1, columnspan=3, sticky='w', pady=(6, 0))
        # City scene (new_cities, caelum_cities.txt): the chapter can load a city scene the project adds with New City
        # (Scenes tab) in place of its city's own; lights, music, objects and NPCs stay the city's. The list is read again
        # each time it opens, so a city made while this window is open shows up.
        from . import new_cities
        self.chapter_key = new_cities.chapter_of(self.asset['name'])
        ttk.Label(files, text='City scene:', foreground='#555').grid(row=2, column=0, sticky='e', padx=(0, 4), pady=(6, 0))
        self.scene = tk.StringVar()
        self.scene_box = ttk.Combobox(files, textvariable=self.scene, state='readonly', width=46, postcommand=self.fill_scene)
        self.scene_box.grid(row=2, column=1, columnspan=3, sticky='w', pady=(6, 0))
        self.scene_box.bind('<<ComboboxSelected>>', lambda _: self.apply_scene())
        self.scene_note = tk.StringVar()
        ttk.Label(files, textvariable=self.scene_note, foreground='#555').grid(row=2, column=4, columnspan=2, sticky='w', padx=(8, 0), pady=(6, 0))
        if project is None or self.chapter_key is None:self.scene_box.state(['disabled'])
        self.fill_scene()
        notebook = ttk.Notebook(window);notebook.pack(fill='both', expand=True, padx=10)
        self.maps_tab, self.chars_tab, self.battles_tab = (ttk.Frame(notebook, padding=6) for _ in range(3))
        notebook.add(self.battles_tab, text='Battles');notebook.add(self.maps_tab, text='Maps');notebook.add(self.chars_tab, text='Characters')
        self.notebook = notebook
        self.build_battles();self.build_maps();self.build_characters()
        buttons = ttk.Frame(window, padding=10);buttons.pack(fill='x')
        ttk.Button(buttons, text='Close', command=self.close).pack(side='right')
        self.save_button = ttk.Button(buttons, text='Save to Project', command=self.save);self.save_button.pack(side='right', padx=6)
        if project is None:self.save_button.state(['disabled'])
        window.protocol('WM_DELETE_WINDOW', self.close)
        self.refresh()

    # ---- helpers ----
    def editable(self, *widgets):
        if self.project is None:
            for w in widgets:w.state(['disabled'])

    def current_bytes(self):
        d = dict(self.d, **{k: v.get().strip() for k, v in self.file_vars.items()})
        return cd.build(d)

    def refresh(self):
        try:changed = self.current_bytes() != self.original
        except FormatError:changed = True
        self.heading.set(cd.summary(self.d) + ('  · unsaved changes' if changed else ''))
        if self.hero:self.city.set(CITY_CHOICES[1] if self.d['flags'] & cd.ALT_CITY else CITY_CHOICES[0])
        self.fill_battles();self.fill_maps();self.fill_chars()

    # ---- city scene ----
    def city_map(self):
        """The stock city this chapter loads now: 0 Hunters, 2 the alternate Hunters city, 1 Arkz."""
        return (2 if self.d['flags'] & cd.ALT_CITY else 0) if self.hero else 1

    def fill_scene(self):
        from . import new_cities
        scenes, chapters = {}, {}
        if self.project is not None:
            try:scenes, chapters = new_cities.load(self.project)
            except FormatError as error:self.scene_note.set(str(error))
        self.scene_labels = {f'{stem} (a copy of {new_cities.TEMPLATES[t]})': stem for stem, t in sorted(scenes.items())}
        self.scene_box.configure(values=[STOCK_SCENE, *self.scene_labels])
        stem = chapters.get(self.chapter_key) if self.chapter_key else None
        self.scene.set(next((label for label, s in self.scene_labels.items() if s == stem), STOCK_SCENE))
        if stem is not None and scenes.get(stem) != self.city_map():
            self.scene_note.set(f'{stem} was copied from {new_cities.TEMPLATES[scenes[stem]]}; this chapter\'s city is '
                                f'{new_cities.TEMPLATES[self.city_map()]}')
        elif stem is not None:
            self.scene_note.set('Applied to the project at once (Undo reverts it)')
        elif self.project is not None and not scenes:
            self.scene_note.set('Make a city scene with New City… in the Scenes tab')
        else:
            self.scene_note.set('')

    def apply_scene(self):
        """Choose the chapter's city scene, as its own Undo step (not part of Save to Project)."""
        from . import new_cities
        if self.project is None or self.chapter_key is None:return
        choice = self.scene.get()
        try:
            if choice == STOCK_SCENE:
                new_cities.assign(self.project, self.chapter_key, None)   # the city scene stays in the project (New City removes it)
            else:
                new_cities.assign(self.project, self.chapter_key, self.scene_labels[choice])
        except FormatError as error:
            messagebox.showerror('City scene', str(error), parent=self.window)
        self.fill_scene();self.on_change()

    def apply_city(self):
        if self.project is None or not self.hero:return
        self.d = cd.set_city(self.d, self.city.get() == CITY_CHOICES[1]);self.refresh();self.fill_scene()

    # ---- battles ----
    def build_battles(self):
        tab = self.battles_tab;tab.columnconfigure(0, weight=1);tab.rowconfigure(0, weight=1)
        cols = ('n', 'type', 'map', 'opponent', 'result', 'flag', 'files')
        self.battles = ttk.Treeview(tab, columns=cols, show='headings', selectmode='browse')
        for c, text, width in zip(cols, ('#', 'Type', 'Map', 'Opponent', 'If won', 'Flag set when won', 'Event / chat files'), (30, 60, 90, 100, 120, 130, 260)):
            self.battles.heading(c, text=text);self.battles.column(c, width=width, anchor='w', stretch=c == 'files')
        self.battles.grid(row=0, column=0, sticky='nsew');self.battles.bind('<<TreeviewSelect>>', lambda _: self.select_battle())
        add_scrollbars(self.battles)
        form = ttk.Frame(tab, padding=(10, 0));form.grid(row=0, column=1, sticky='n')
        self.bvars = {}
        rows = (('type', 'Type', [f'{k} {v}' for k, v in cd.TYPES.items()]), ('map', 'Map number (MATCH) / count (COUNT)', None),
                ('opponent', 'Opponent', ['ALL'] + list(cd.CHARACTERS)), ('result', 'If won', [f'{k} {v}' for k, v in cd.RESULTS.items()]),
                ('chain', 'CHAIN: continue with battle #', None), ('flag', 'Flag set when won (empty = none)', None),
                ('event_a', 'Event file, scene 0x14', None), ('event_b', 'Event file, scene 0x15 (character episode)', None),
                ('ai_talk', 'CPU chat file', None), ('options', 'Language-suffix bits (1/2/4)', None))
        for r, (key, label, choices) in enumerate(rows):
            ttk.Label(form, text=label + ':', foreground='#555', wraplength=210, justify='left').grid(row=r, column=0, sticky='nw', pady=1, padx=(0, 6))
            var = tk.StringVar();self.bvars[key] = var
            w = ttk.Combobox(form, textvariable=var, values=choices, state='readonly', width=20) if choices else ttk.Entry(form, textvariable=var, width=22)
            w.grid(row=r, column=1, sticky='w', pady=1);self.editable(w)
        bar = ttk.Frame(form);bar.grid(row=len(rows), column=0, columnspan=2, sticky='w', pady=(8, 0))
        for text, command in (('Apply', self.apply_battle), ('Add', self.add_battle), ('Delete', self.delete_battle)):
            b = ttk.Button(bar, text=text, command=command);b.pack(side='left', padx=(0, 6));self.editable(b)
        self.current_battle = None

    def fill_battles(self):
        self.battles.delete(*self.battles.get_children())
        for i, b in enumerate(self.d['battles']):
            files = ', '.join(f'{label} {b[k]}' for k, label in (('event_a', 'event 0x14:'), ('event_b', 'event 0x15:'), ('ai_talk', 'chat:')) if b[k])
            result = cd.RESULTS.get(b['result'], b['result']) + (f' → #{b["chain"]}' if b['result'] == 3 else '')
            where = f'm000{b["map"]:03d}p' if b['type'] == 1 else f'count {b["map"]}'
            self.battles.insert('', 'end', iid=str(i), values=(i, cd.TYPES.get(b['type'], b['type']), where, cd.character(b['opponent']), result,
                                                             '' if b['flag'] == cd.NO_FLAG else b['flag'], files))
        if self.current_battle is not None and self.battles.exists(str(self.current_battle)):self.battles.selection_set(str(self.current_battle))

    def select_battle(self):
        sel = self.battles.selection()
        if not sel:return
        self.current_battle = i = int(sel[0]);b = self.d['battles'][i]
        self.bvars['type'].set(f'{b["type"]} {cd.TYPES.get(b["type"], "")}');self.bvars['result'].set(f'{b["result"]} {cd.RESULTS.get(b["result"], "")}')
        self.bvars['opponent'].set(cd.character(b['opponent']));self.bvars['map'].set(str(b['map']));self.bvars['chain'].set(str(b['chain']))
        self.bvars['flag'].set('' if b['flag'] == cd.NO_FLAG else str(b['flag']));self.bvars['options'].set(str(b['options']))
        for k in cd.STRING_FIELDS:self.bvars[k].set(b[k])

    def apply_battle(self):
        if self.current_battle is None or self.project is None:return
        try:
            v = {k: var.get().strip() for k, var in self.bvars.items()}
            opponent = cd.ALL if v['opponent'] == 'ALL' else cd.CHARACTERS.index(v['opponent'])
            b = dict(self.d['battles'][self.current_battle], type=int(v['type'].split()[0]), result=int(v['result'].split()[0]), opponent=opponent,
                     map=int(v['map'], 0), chain=int(v['chain'] or 0, 0) if v['chain'] else 0, flag=int(v['flag'], 0) if v['flag'] else cd.NO_FLAG,
                     options=int(v['options'] or 0, 0), **{k: v[k] for k in cd.STRING_FIELDS})
            if b['result'] == 3 and not 0 <= b['chain'] < len(self.d['battles']):raise FormatError('CHAIN needs an existing battle number')
            battles = list(self.d['battles']);battles[self.current_battle] = b;cd.build(dict(self.d, battles=battles))
        except (ValueError, FormatError) as error:
            messagebox.showerror('Battle', str(error), parent=self.window);return
        self.d['battles'] = battles;self.refresh()

    def add_battle(self):
        if self.project is None:return
        base = self.d['battles'][self.current_battle] if self.current_battle is not None else {
            'type': 1, 'result': 0, 'flag': cd.NO_FLAG, 'chain': 0, 'options': 7, 'event_a': '', 'ai_talk': '', 'event_b': '',
            'map': self.d['maps'][0]['map'] if self.d['maps'] else 0, 'opponent': cd.ALL}
        self.d['battles'].append(dict(base));self.current_battle = len(self.d['battles']) - 1;self.refresh();self.select_battle()

    def delete_battle(self):
        if self.current_battle is None or self.project is None:return
        if any(b['result'] == 3 and b['chain'] >= self.current_battle for b in self.d['battles']) and not messagebox.askyesno(
                'Battle', 'CHAIN rows point to this or a later battle number; their targets are not renumbered. Delete anyway?', parent=self.window):
            return
        del self.d['battles'][self.current_battle];self.current_battle = None;self.refresh()

    # ---- maps ----
    def build_maps(self):
        tab = self.maps_tab;tab.columnconfigure(0, weight=1);tab.rowconfigure(0, weight=1)
        self.maps = ttk.Treeview(tab, columns=('map', 'flag', 'reward'), show='headings', selectmode='browse')
        for c, text, width in (('map', 'Battle map', 120), ('flag', 'Offered while flag', 140), ('reward', 'Flag value at reward', 160)):
            self.maps.heading(c, text=text);self.maps.column(c, width=width, anchor='w')
        self.maps.grid(row=0, column=0, sticky='nsew')
        add_scrollbars(self.maps)
        form = ttk.Frame(tab, padding=(10, 0));form.grid(row=0, column=1, sticky='n')
        ttk.Label(form, text='Map number:').grid(row=0, column=0, sticky='w');self.map_var = tk.StringVar()
        e = ttk.Entry(form, textvariable=self.map_var, width=8);e.grid(row=0, column=1, sticky='w');self.editable(e)
        self.map_reward = tk.BooleanVar();c = ttk.Checkbutton(form, text='Keep offered after the reward', variable=self.map_reward);c.grid(row=1, column=0, columnspan=2, sticky='w');self.editable(c)
        bar = ttk.Frame(form);bar.grid(row=2, column=0, columnspan=2, sticky='w', pady=(8, 0))
        for text, command in (('Apply', self.apply_map), ('Add', self.add_map), ('Delete', self.delete_map)):
            b = ttk.Button(bar, text=text, command=command);b.pack(side='left', padx=(0, 6));self.editable(b)
        self.maps.bind('<<TreeviewSelect>>', lambda _: self.select_map())

    def fill_maps(self):
        self.maps.delete(*self.maps.get_children())
        for i, m in enumerate(self.d['maps']):
            self.maps.insert('', 'end', iid=str(i), values=(f'm000{m["map"]:03d}p', 2000 + m['map'], 'set (kept)' if m['reward'] else 'cleared (withdrawn)'))

    def select_map(self):
        sel = self.maps.selection()
        if sel:m = self.d['maps'][int(sel[0])];self.map_var.set(str(m['map']));self.map_reward.set(m['reward'])

    def apply_map(self, append=False):
        if self.project is None:return
        sel = self.maps.selection()
        try:
            value = int(self.map_var.get(), 0)
            if not 0 <= value < 1000:raise ValueError('map numbers are 0-999')
        except ValueError as error:
            messagebox.showerror('Map', str(error), parent=self.window);return
        if append or not sel:self.d['maps'].append({'map': value, 'reward': self.map_reward.get(), 'bit30': False})
        else:self.d['maps'][int(sel[0])].update(map=value, reward=self.map_reward.get())
        self.refresh()

    def add_map(self):self.apply_map(append=True)

    def delete_map(self):
        sel = self.maps.selection()
        if sel and self.project is not None:del self.d['maps'][int(sel[0])];self.refresh()

    # ---- characters ----
    def build_characters(self):
        tab = self.chars_tab
        ttk.Label(tab, foreground='#555', wraplength=900, justify='left', text=(
            'Tick the story characters decks may use in this chapter. "At reward" is the value their flag (6000+n) gets when '
            'the chapter reward is granted.')).grid(row=0, column=0, columnspan=8, sticky='w', pady=(0, 6))
        self.char_vars = {}
        for i, name in enumerate(cd.CHARACTERS):
            used, reward = tk.BooleanVar(), tk.BooleanVar();self.char_vars[i] = (used, reward)
            r, c = 1 + i % 14, (i // 14) * 3
            a = ttk.Checkbutton(tab, text=name, variable=used, command=self.apply_chars);a.grid(row=r, column=c, sticky='w', padx=(0, 4))
            b = ttk.Checkbutton(tab, text='at reward', variable=reward, command=self.apply_chars);b.grid(row=r, column=c + 1, sticky='w', padx=(0, 24))
            self.editable(a, b)

    def fill_chars(self):
        current = {c['character']: c['reward'] for c in self.d['characters']}
        for i, (used, reward) in self.char_vars.items():used.set(i in current);reward.set(current.get(i, False))

    def apply_chars(self):
        if self.project is None:return
        order = [c['character'] for c in self.d['characters']];chosen = []
        for i in order + [i for i in self.char_vars if i not in order]:   # keep the file's order, new ones last
            used, reward = self.char_vars[i]
            if used.get():chosen.append({'character': i, 'reward': reward.get()})
        self.d['characters'] = chosen;self.refresh()

    # ---- save ----
    def save(self):
        if self.project is None:return
        try:
            data = self.current_bytes();cd.apply(self.project, self.asset_id, data)
        except FormatError as error:
            messagebox.showerror('Save chapter', str(error), parent=self.window);return
        from .scene_import import Reader
        self.original = Reader(self.report, self.project).read(self.asset_id);self.d = cd.parse(self.original);self.refresh();self.on_change()

    def close(self):
        try:changed = self.current_bytes() != self.original
        except FormatError:changed = True
        if changed and self.project is not None and not messagebox.askyesno('Chapter', 'Close without saving the changes?', parent=self.window):
            return
        self.window.destroy()
