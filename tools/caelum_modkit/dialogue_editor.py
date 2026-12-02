"""Dialogue… window (Edit Map… on a download quest): the map's three messages and each CPU's battle lines
(map_dialogue.py) for this language file; Apply stores them as one Undo step (Project.edit_map_dialogue)."""
import tkinter as tk
from tkinter import ttk, messagebox

from . import map_dialogue as md, opponents, uistate
from .scroll_frame import add_scrollbars
from .formats import FormatError


class DialogueEditor:
    def __init__(self, root, project, asset_id, changed):
        self.project, self.asset_id, self.changed = project, asset_id, changed
        self.lang = project.map_language(asset_id)
        data = project.map_bytes(asset_id)
        self.dialogue = md.parse(data, self.lang)
        name_lang = opponents.name_language(project.report, self.lang)
        names = []
        for i in range(3):
            try:names.append(opponents.name_text(data, i, name_lang))
            except FormatError:names.append('')
        self.window = w = tk.Toplevel(root)
        w.title(f"Map dialogue · language {self.lang.upper()}")
        uistate.center(w, 980, 720, (860, 620));w.transient(root);w.grab_set()
        body = ttk.Frame(w, padding=12);body.pack(fill='both', expand=True);body.columnconfigure(1, weight=1)
        ttk.Label(body, wraplength=940, justify='left', foreground='#555',
                  text='Messages show before the battle, after it and when the player picks a deck (leave one empty for none). '
                       'Each CPU speaks a line when a situation happens and the chance (percent) rolls; the game picks one of '
                       'its lines before the first empty one or one starting with ^. Up to 13 situations per CPU. These texts '
                       'belong to this language file only.').grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
        self.messages = {}
        for row, (key, (_, label)) in enumerate(md.MESSAGES.items(), start=1):
            ttk.Label(body, text=label + ':').grid(row=row, column=0, sticky='nw', padx=(0, 8), pady=2)
            text = tk.Text(body, height=3, wrap='word', font=('TkDefaultFont', 10))
            text.insert('1.0', self.dialogue['messages'][key].replace('\r', ''));text.grid(row=row, column=1, sticky='ew', pady=2)
            self.messages[key] = text
        bar = ttk.Frame(body);bar.grid(row=4, column=0, columnspan=2, sticky='w', pady=(12, 4))
        ttk.Label(bar, text='CPU:').pack(side='left')
        self.group_labels = [f'Deck {i + 1}' + (f' · {names[i]}' if names[i] else '') for i in range(3)]
        self.group = tk.StringVar(value=self.group_labels[0])
        box = ttk.Combobox(bar, textvariable=self.group, values=self.group_labels, state='readonly', width=30)
        box.pack(side='left', padx=6);box.bind('<<ComboboxSelected>>', lambda _: self.show_group())
        table = ttk.Frame(body);table.grid(row=5, column=0, columnspan=2, sticky='nsew');body.rowconfigure(5, weight=1)
        self.rows = {}
        canvas = tk.Canvas(table, highlightthickness=0);scroll = ttk.Scrollbar(table, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set);canvas.pack(side='left', fill='both', expand=True);scroll.pack(side='right', fill='y')
        add_scrollbars(canvas, vertical=scroll)
        self.grid_frame = ttk.Frame(canvas);canvas.create_window(0, 0, window=self.grid_frame, anchor='nw')
        self.grid_frame.bind('<Configure>', lambda _: canvas.configure(scrollregion=canvas.bbox('all')))
        # per group: {situation: (used var, chance var, [line vars])}
        self.vars = [self.group_vars(g) for g in range(3)]
        self.shown = None
        self.show_group()
        buttons = ttk.Frame(w, padding=10);buttons.pack(fill='x')
        ttk.Button(buttons, text='Close', command=w.destroy).pack(side='right')
        ttk.Button(buttons, text='Apply', command=self.apply).pack(side='right', padx=6)

    def group_vars(self, group):
        found = {r['situation']: r for r in self.dialogue['groups'][group]}
        out = {}
        for situation in md.SITUATIONS:
            row = found.get(situation)
            out[situation] = (tk.BooleanVar(value=row is not None), tk.StringVar(value=str(row['chance']) if row else '100'),
                              [tk.StringVar(value=row['lines'][k] if row else '') for k in range(md.LINES)])
        return out

    def show_group(self):
        for child in self.grid_frame.winfo_children():child.destroy()
        self.shown = self.group_labels.index(self.group.get())
        f = self.grid_frame
        for col, title in enumerate(('Situation', 'Speaks', 'Chance %', 'Lines (one is picked at random)')):
            ttk.Label(f, text=title, foreground='#555').grid(row=0, column=col, sticky='w', padx=4)
        for row, (situation, label) in enumerate(md.SITUATIONS.items(), start=1):
            used, chance, lines = self.vars[self.shown][situation]
            ttk.Label(f, text=f'{situation}: {label}', wraplength=230, justify='left').grid(row=row, column=0, sticky='nw', padx=4, pady=3)
            ttk.Checkbutton(f, variable=used).grid(row=row, column=1, sticky='n', pady=3)
            ttk.Entry(f, textvariable=chance, width=5).grid(row=row, column=2, sticky='n', padx=4, pady=3)
            lines_frame = ttk.Frame(f);lines_frame.grid(row=row, column=3, sticky='w', pady=3)
            for k, var in enumerate(lines):
                ttk.Entry(lines_frame, textvariable=var, width=58).grid(row=k // 2, column=k % 2, padx=2, pady=1)

    def changes(self):
        """The edit for Project.edit_map_dialogue: the messages and every situation of every CPU (changed or not)."""
        out = {'messages': {k: t.get('1.0', 'end-1c') for k, t in self.messages.items()}, 'groups': {}}
        for k in out['messages']:
            if out['messages'][k] == self.dialogue['messages'][k].replace('\r', ''):
                out['messages'][k] = self.dialogue['messages'][k]   # untouched text keeps its \r line ends
        for g in range(3):
            found = {r['situation']: r for r in self.dialogue['groups'][g]}
            group = {}
            for situation, (used, chance, lines) in self.vars[g].items():
                if not used.get():
                    if situation in found:group[situation] = None
                    continue
                try:value = int(chance.get())
                except ValueError:raise FormatError(f'{self.group_labels[g]}, situation {situation}: the chance is a number 0-100')
                entry = {'chance': value, 'lines': [v.get() for v in lines]}
                old = found.get(situation)
                if old is None or old['chance'] != value or old['lines'] != entry['lines']:group[situation] = entry
            if group:out['groups'][g] = group
        return out

    def apply(self):
        try:
            self.project.edit_map_dialogue(self.asset_id, self.changes())
        except FormatError as error:
            messagebox.showerror('Map dialogue', str(error), parent=self.window);return
        self.dialogue = md.parse(self.project.map_bytes(self.asset_id), self.lang)
        self.changed()
