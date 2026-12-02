"""Download quest windows: the texts / kind / stage form the New Quest wizard (Free Battle quest) and Edit Download
Quest… share, and the Edit Download Quest window (download_quests.py)."""
import tkinter as tk
from tkinter import ttk, messagebox

from . import download_quests as dq
from .formats import FormatError

# Stages a server map may use: the disc's own scenes (10 and 16 are New Scene slots, which a player without the modpack
# does not have).
from .new_scenes import STOCK_NAMES
STAGES = dict(sorted(STOCK_NAMES.items()))
KINDS = {'Free battle (no story; players or CPU decks)': dq.FREE_CATEGORY, 'Quest (CPU opponents with dialogue and rewards)': 2}


class QuestForm:
    """Per-language texts (name, location, quest name, description), kind and stage, in a frame."""

    def __init__(self, parent, maps, row=0, languages=None):
        self.maps = maps
        self.languages = [l for l in dq.LANGUAGES if l in maps and (languages is None or l in languages)]
        self.texts = {lang: {key: dq.text(maps[lang], key, lang) for key in dq.TEXTS} for lang in self.languages}
        first = maps['e' if 'e' in maps else self.languages[0]]
        self.frame = f = ttk.Frame(parent);f.grid(row=row, column=0, sticky='nsew');f.columnconfigure(1, weight=1)
        ttk.Label(f, text='Language:').grid(row=0, column=0, sticky='w')
        self.lang = tk.StringVar(value=dq.LANGUAGE_NAMES[self.languages[0]])
        box = ttk.Combobox(f, textvariable=self.lang, state='readonly', width=14,
                           values=[dq.LANGUAGE_NAMES[l] for l in self.languages])
        box.grid(row=0, column=1, sticky='w', pady=(0, 6));box.bind('<<ComboboxSelected>>', lambda _: self.switch())
        self.shown = self.languages[0]
        self.vars = {}
        for i, key in enumerate(('name', 'location', 'quest_name')):
            offset, size, label = dq.TEXTS[key]
            ttk.Label(f, text=f'{label} (at most {size - 1} bytes):').grid(row=1 + i, column=0, sticky='w', padx=(0, 8))
            self.vars[key] = tk.StringVar()
            ttk.Entry(f, textvariable=self.vars[key], width=50).grid(row=1 + i, column=1, sticky='ew', pady=1)
        ttk.Label(f, text='Description:').grid(row=4, column=0, sticky='nw', padx=(0, 8))
        self.description = tk.Text(f, height=5, width=50, wrap='word', font=('TkDefaultFont', 10))
        self.description.grid(row=4, column=1, sticky='ew', pady=1)
        ttk.Label(f, text='Kind:').grid(row=5, column=0, sticky='nw', padx=(0, 8), pady=(10, 0))
        category = first[dq.CATEGORY]
        self.kind = tk.StringVar(value=next(k for k, v in KINDS.items() if (v <= 2) == (category <= 2)))
        kinds = ttk.Frame(f);kinds.grid(row=5, column=1, sticky='w', pady=(10, 0))
        for k in KINDS:
            ttk.Radiobutton(kinds, text=k, value=k, variable=self.kind).pack(anchor='w')
        self.category = category
        ttk.Label(f, text='Stage (battle scene):').grid(row=6, column=0, sticky='w', padx=(0, 8), pady=(6, 0))
        stage = first[dq.STAGE]
        labels = [f'{n}: {name}' for n, name in STAGES.items()]
        self.stage = tk.StringVar(value=next((l for l in labels if int(l.split(':')[0]) == stage), f'{stage}: (template)'))
        ttk.Combobox(f, textvariable=self.stage, values=labels, state='readonly', width=30).grid(row=6, column=1, sticky='w', pady=(6, 0))
        i = dq.info(first)
        ttk.Label(f, foreground='#555', wraplength=560, justify='left',
                  text=f"From the template: {i['width']} x {i['height']} grid, {i['human_slots']} player and {i['cpu_slots']} CPU "
                       f"slot(s){', rewards ' + ', '.join(f'#{c:04X}' for c in i['rewards']) if i['rewards'] else ''}. Edit → Map… (Quests "
                       f"tab) changes the grid, starts, rules, CPU decks, map AI and dialogue afterwards.").grid(row=7, column=0, columnspan=2, sticky='w', pady=(8, 0))
        self.load(self.shown)

    def load(self, lang):
        for key, var in self.vars.items():var.set(self.texts[lang][key])
        self.description.delete('1.0', 'end');self.description.insert('1.0', self.texts[lang]['description'].replace('\r', ''))

    def store(self):
        lang = self.shown
        for key, var in self.vars.items():self.texts[lang][key] = var.get()
        old = self.texts[lang]['description']
        typed = self.description.get('1.0', 'end-1c')
        if typed != old.replace('\r', ''):   # a description with \r line ends stays as it was unless edited
            self.texts[lang]['description'] = typed

    def switch(self):
        self.store()
        self.shown = next(l for l in self.languages if dq.LANGUAGE_NAMES[l] == self.lang.get())
        self.load(self.shown)

    def values(self):
        """(texts {lang: {key: text}}, category, stage)."""
        self.store()
        chosen = KINDS[self.kind.get()]
        category = self.category if (chosen <= 2) == (self.category <= 2) else chosen   # a quest keeps its own category 0-2
        return {l: dict(t) for l, t in self.texts.items()}, category, int(self.stage.get().split(':')[0])


class DownloadQuestWindow:
    """Edit Download Quest…: the texts, kind and stage of a project's download quest (every language; one Undo step)."""

    def __init__(self, root, project, asset_id, on_change):
        import re
        self.project, self.on_change = project, on_change
        m = dq.PATH.fullmatch(project.report['assets'][asset_id]['name'])
        if not m:raise FormatError('Select a download quest file (DownloadQuests/m<number>p_<language>.bin)')
        self.number = int(m[1])
        files = dq.project_maps(project).get(self.number)
        if not files:raise FormatError('This download quest was removed (Undo); Redo brings it back')
        self.maps = {lang: dq.current(project, a['id']) for lang, a in files.items()}
        self.window = w = tk.Toplevel(root)
        w.title(f'Download quest {self.number}')
        from . import uistate
        uistate.center(w, 760, 560, (680, 480))
        body = ttk.Frame(w, padding=14);body.pack(fill='both', expand=True);body.columnconfigure(0, weight=1)
        ttk.Label(body, wraplength=700, justify='left',
                  text=f'Map {self.number} for the server: Export → Download Quest (.mnm)… writes the files for Teaserv / newserv '
                       '(system/ep3/maps/<category>/). Texts can differ per language; everything else is shared.').grid(row=0, column=0, sticky='w', pady=(0, 10))
        self.form = QuestForm(body, self.maps, row=1)
        bar = ttk.Frame(w, padding=10);bar.pack(fill='x')
        ttk.Button(bar, text='Close', command=w.destroy).pack(side='right')
        ttk.Button(bar, text='Save to Project', command=self.save).pack(side='right', padx=6)
        w.transient(root)

    def save(self):
        texts, category, stage = self.form.values()
        try:
            changed = dq.edit(self.project, self.number, texts=texts, category=category, stage=stage)
        except FormatError as error:
            messagebox.showerror('Download quest', str(error), parent=self.window);return
        if changed:
            self.on_change()
        messagebox.showinfo('Download quest', f'{len(changed)} language file(s) changed.' if changed else 'Nothing changed.', parent=self.window)
