"""New City wizard (Scenes tab tool): a city scene for story chapters, from a stock city.

Steps: welcome (this project's city scenes and the chapters that load them, with Remove), template (the Hunters city
map_city00, the Arkz city map_city01 or the alternate Hunters city map_city02), summary. Finish stores it through
new_cities.create (one Undo step) as map_city03, map_city04, ...; a chapter then chooses it in its Chapter window
(Quests tab, City scene). Everything Caelum needs is described in new_cities.
"""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import new_cities
from .formats import FormatError

STEPS = ('Welcome', 'Template', 'Summary')
SIDEBAR = '#22344f'
NAMES = {0: 'Hunters city', 1: 'Arkz city', 2: 'Alternate Hunters city'}


def chapters_text(chapters):
    return ', '.join(f"{'Hunters' if side == 'H' else 'Arkz'} {n}" for side, n in chapters)


class CityWizard:
    def __init__(self, root, report, project, on_done=None):
        if project is None:raise FormatError('Open or create a project first: a new city is part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        self.templates = [t for t in new_cities.TEMPLATES if new_cities.template_files(report, t)]
        if not self.templates:raise FormatError('This disc has no city scenes to copy')
        self.window = window = tk.Toplevel(root)
        window.title('New City')
        from . import uistate
        uistate.center(window, 860, 560, (740, 500));window.minsize(740, 500)
        window.columnconfigure(1, weight=1);window.rowconfigure(0, weight=1)
        side = tk.Frame(window, background=SIDEBAR, width=190);side.grid(row=0, column=0, sticky='ns');side.pack_propagate(False)
        window.columnconfigure(0, minsize=190)
        tk.Label(side, text='New City', fg='white', bg=SIDEBAR, font=('TkDefaultFont', 13, 'bold'), anchor='w').pack(fill='x', padx=14, pady=(18, 14))
        self.step_labels = []
        for name in STEPS:
            label = tk.Label(side, text=name, fg='#c9d3e3', bg=SIDEBAR, anchor='w', font=('TkDefaultFont', 10))
            label.pack(fill='x', padx=18, pady=3);self.step_labels.append(label)
        self.body = ttk.Frame(window, padding=(20, 16, 20, 8));self.body.grid(row=0, column=1, sticky='nsew')
        self.body.columnconfigure(0, weight=1);self.body.rowconfigure(1, weight=1)
        self.heading = ttk.Label(self.body, font=('TkDefaultFont', 12, 'bold'));self.heading.grid(row=0, column=0, sticky='w', pady=(0, 10))
        self.content = None
        bar = ttk.Frame(window, padding=(12, 8));bar.grid(row=1, column=0, columnspan=2, sticky='ew')
        self.cancel = ttk.Button(bar, text='Cancel', command=window.destroy);self.cancel.pack(side='right')
        self.finish = ttk.Button(bar, text='Finish', command=self.done);self.finish.pack(side='right', padx=(0, 12))
        self.next = ttk.Button(bar, text='Next >', command=lambda: self.go(1));self.next.pack(side='right', padx=(0, 4))
        self.back = ttk.Button(bar, text='< Back', command=lambda: self.go(-1));self.back.pack(side='right', padx=(0, 4))
        self.template = self.templates[0]
        self.stem = new_cities.free_stem(project)
        self.step = 0
        self.show()

    # ---- navigation
    def go(self, delta):
        try:
            if delta > 0 and STEPS[self.step] == 'Welcome' and self.stem is None:
                raise FormatError(f'This project already has every city scene up to {new_cities.stem_of(new_cities.LAST)}')
        except FormatError as error:
            messagebox.showerror('New City', str(error), parent=self.window);return
        self.step = max(0, min(len(STEPS) - 1, self.step + delta))
        self.show()

    def show(self):
        for i, label in enumerate(self.step_labels):
            label.configure(fg='white' if i == self.step else '#c9d3e3', font=('TkDefaultFont', 10, 'bold' if i == self.step else 'normal'))
        if self.content is not None:self.content.destroy()
        self.content = ttk.Frame(self.body);self.content.grid(row=1, column=0, sticky='nsew');self.content.columnconfigure(1, weight=1)
        self.heading.configure(text=STEPS[self.step])
        getattr(self, 'page_' + STEPS[self.step].lower())(self.content)
        self.back.state(['!disabled'] if self.step else ['disabled'])
        self.next.state(['!disabled'] if self.step < len(STEPS) - 1 else ['disabled'])
        self.finish.state(['!disabled'] if self.step == len(STEPS) - 1 else ['disabled'])

    # ---- pages
    def page_welcome(self, f):
        ttk.Label(f, wraplength=600, justify='left', text=(
            "A new city starts as a copy of a stock city's scene and object placements. Edit its scene in Scenes and its objects and warps in Quests → Placement sets. Choose it for a story chapter in the Chapter window's City scene list; several chapters can share one. Chapter NPCs, scripts, lighting and music keep their existing settings.")).grid(row=0, column=0, columnspan=3, sticky='w')
        try:
            scenes, chapters = new_cities.load(self.project)
        except FormatError as error:
            scenes, chapters = {}, {};messagebox.showerror('New City', str(error), parent=self.window)
        ttk.Label(f, text=f"This project's new cities ({len(scenes)}):").grid(row=1, column=0, sticky='w', pady=(14, 4))
        box = tk.Listbox(f, height=6, activestyle='none', exportselection=False);box.grid(row=2, column=0, columnspan=3, sticky='nsew')
        add_scrollbars(box)
        stems = sorted(scenes)
        for stem in stems:
            used = sorted(c for c, s in chapters.items() if s == stem)
            box.insert('end', f'{stem}: copy of {new_cities.TEMPLATES[scenes[stem]]}  (chapters: {chapters_text(used) or "none yet"})')
        def remove():
            if not box.curselection():return
            stem = stems[box.curselection()[0]]
            used = sorted(c for c, s in chapters.items() if s == stem)
            question = (f'Remove {stem} and its scene files from the project? {chapters_text(used)} go back to their own '
                        'city. Undo brings it back.' if used else
                        f'Remove {stem} and its scene files from the project? Undo brings it back.')
            if not messagebox.askyesno('New City', question, parent=self.window):return
            try:new_cities.remove(self.project, stem)
            except FormatError as error:messagebox.showerror('New City', str(error), parent=self.window);return
            if self.on_done:self.on_done(None)
            self.stem = new_cities.free_stem(self.project);self.show()
        ttk.Button(f, text='Remove selected', command=remove).grid(row=3, column=0, sticky='w', pady=6)

    def page_template(self, f):
        ttk.Label(f, text='Copy this city:').grid(row=0, column=0, sticky='w')
        box = tk.Listbox(f, height=4, activestyle='none', exportselection=False);box.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=6)
        add_scrollbars(box)
        for t in self.templates:
            box.insert('end', f'{NAMES[t]}  ({new_cities.TEMPLATES[t]})')
            if t == self.template:box.selection_set('end')
        def pick(_):
            if box.curselection():self.template = self.templates[box.curselection()[0]]
        box.bind('<<ListboxSelect>>', pick)
        ttk.Label(f, foreground='#555', wraplength=600, justify='left', text=(
            "The copy includes the scene and its objects, using the project's current edits. Edit the new city's objects and warps in Quests → Placement sets. Chapter NPCs and chapter objects remain in their chapter's placement files.")).grid(row=2, column=0, columnspan=2, sticky='w')

    def page_summary(self, f):
        base = new_cities.TEMPLATES[self.template]
        text = (f'New city: {self.stem}\n'
                f'Copy of: {base} ({new_cities.TEMPLATE_LABELS[self.template]})\n'
                f'Scene files: Scene/{self.stem}_00n.rel and its companions\n\n'
                'Finish adds it to the project (Undo removes it). It appears under City scenes > Custom cities for editing. '
                'To use it, open a chapter in the Quests tab (View Chapter…) and choose it under City scene. Save the project '
                'and build the modpack to play it in Caelum.')
        ttk.Label(f, text=text, wraplength=600, justify='left').grid(row=0, column=0, sticky='w')

    # ---- result
    def done(self):
        try:
            stem = new_cities.create(self.project, self.template)
        except FormatError as error:
            messagebox.showerror('New City', str(error), parent=self.window);return
        self.window.destroy()
        if self.on_done:self.on_done(stem)
