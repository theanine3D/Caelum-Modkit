"""New Scene wizard (Scenes tab tool): makes a battle stage the original game never had, from a stock stage.

Steps: welcome (this project's new scenes, with Remove and Change battles), stage (one of the two free stages), template
(the stock stage to copy), battles (the maps that are fought on the new stage), summary. Finish stores it through
new_scenes.create (one Undo step); Change battles goes through new_scenes.move_maps. Everything the game needs is
described in new_scenes.
"""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import new_scenes
from .formats import FormatError

STEPS = ('Welcome', 'Stage', 'Template', 'Battles', 'Summary')
SIDEBAR = '#22344f'


class SceneWizard:
    def __init__(self, root, report, project, on_done=None):
        if project is None:raise FormatError('Open or create a project first: a new scene is part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        self.names = new_scenes.location_names(project)
        self.templates = new_scenes.templates(report)
        self.window = window = tk.Toplevel(root)
        window.title('New Scene')
        from . import uistate
        uistate.center(window, 900, 620, (780, 540));window.minsize(780, 540)
        window.columnconfigure(1, weight=1);window.rowconfigure(0, weight=1)
        side = tk.Frame(window, background=SIDEBAR, width=190);side.grid(row=0, column=0, sticky='ns');side.pack_propagate(False)
        window.columnconfigure(0, minsize=190)
        tk.Label(side, text='New Scene', fg='white', bg=SIDEBAR, font=('TkDefaultFont', 13, 'bold'), anchor='w').pack(fill='x', padx=14, pady=(18, 14))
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
        # choices
        free = new_scenes.free_slots(project)
        self.stage = tk.IntVar(value=free[0] if free else 0)
        self.template = None
        self.editing = None          # a new scene whose battles are being changed (Welcome > Change battles)
        self.filter = tk.StringVar()
        self.maps = set()
        self.step = 0
        self.show()

    # ---- navigation
    def go(self, delta):
        try:
            if delta > 0:self.check_step()
        except FormatError as error:
            messagebox.showerror('New Scene', str(error), parent=self.window);return
        if self.editing is not None and delta < 0 and STEPS[self.step] == 'Battles':
            self.editing = None;self.maps = set();self.step = 0;self.show();return
        self.step = max(0, min(len(STEPS) - 1, self.step + delta))
        self.show()

    def show(self):
        for i, label in enumerate(self.step_labels):
            label.configure(fg='white' if i == self.step else '#c9d3e3', font=('TkDefaultFont', 10, 'bold' if i == self.step else 'normal'))
        if self.content is not None:self.content.destroy()
        self.content = ttk.Frame(self.body);self.content.grid(row=1, column=0, sticky='nsew');self.content.columnconfigure(1, weight=1)
        self.heading.configure(text=STEPS[self.step] if self.editing is None else f'{STEPS[self.step]} (stage {self.editing})')
        getattr(self, 'page_' + STEPS[self.step].lower())(self.content)
        self.back.state(['!disabled'] if self.step else ['disabled'])
        self.next.state(['!disabled'] if self.step < len(STEPS) - 1 else ['disabled'])
        self.finish.state(['!disabled'] if self.step == len(STEPS) - 1 else ['disabled'])

    def check_step(self):
        name = STEPS[self.step]
        if name == 'Welcome' and not new_scenes.free_slots(self.project):
            raise FormatError('Both free stages (10 and 16) already have a new scene in this project: remove one to make another')
        if name == 'Stage' and self.stage.get() not in new_scenes.free_slots(self.project):raise FormatError('Choose a free stage')
        if name == 'Template' and self.template is None:raise FormatError('Choose the stage the new scene starts from')

    def location(self, stage):
        return self.names.get(stage) or new_scenes.base_of(stage)

    # ---- pages
    def page_welcome(self, f):
        ttk.Label(f, wraplength=620, justify='left', text=(
            'A new scene is a battle stage the game never had. It starts as a copy of a stock stage - its scenery, '
            'collision, sky and lighting - and you then change it like any scene in this tab (Export glTF… / Import, '
            'Replace Scene Part with GLB…). The game has room for two: stages 10 and 16 are in its stage list but have no '
            'files on the disc.\n\n'
            'Battles use a new scene when their map is moved onto its stage (the Battles step). The new stage plays '
            'duel2.adx, uses the Unguis Lapis battle camera module and has no stage props (for example Via Tubus\'s '
            'trains); its light and fog start as the template\'s. New scenes are offline content: online battles use '
            'the stock maps.')).grid(row=0, column=0, columnspan=3, sticky='w')
        made = new_scenes.present(self.project)
        ttk.Label(f, text=f"This project's new scenes ({len(made)}):").grid(row=1, column=0, sticky='w', pady=(14, 4))
        box = tk.Listbox(f, height=4, activestyle='none', exportselection=False);box.grid(row=2, column=0, columnspan=3, sticky='nsew')
        add_scrollbars(box)
        stages = sorted(made)
        for stage in stages:
            on = [n for n, _, _, s in new_scenes.map_list(self.project) if s == stage]
            box.insert('end', f"Stage {stage} ({new_scenes.SLOTS[stage]}): copy of {made[stage]} ({self.location(new_scenes.templates_stage(made[stage]))})"
                              f", {len(on)} battle(s)")
        def remove():
            if not box.curselection():return
            stage = stages[box.curselection()[0]]
            if not messagebox.askyesno('New Scene', f'Remove the new scene of stage {stage}? Its maps go back to their own '
                                       'stages. Undo brings it back.', parent=self.window):return
            try:new_scenes.remove(self.project, stage)
            except FormatError as error:messagebox.showerror('New Scene', str(error), parent=self.window);return
            if self.on_done:self.on_done(None)
            self.show()
        def battles():
            if not box.curselection():return
            self.editing = stages[box.curselection()[0]]
            self.maps = {n for n, _, _, s in new_scenes.map_list(self.project) if s == self.editing}
            self.step = STEPS.index('Battles');self.show()
        ttk.Button(f, text='Remove selected', command=remove).grid(row=3, column=0, sticky='w', pady=6)
        ttk.Button(f, text='Change battles of selected', command=battles).grid(row=3, column=1, sticky='w', pady=6, padx=6)

    def page_stage(self, f):
        free = new_scenes.free_slots(self.project)
        ttk.Label(f, text='The new scene becomes stage:').grid(row=0, column=0, sticky='w', pady=(0, 8))
        for i, stage in enumerate(sorted(new_scenes.SLOTS)):
            state = 'normal' if stage in free else 'disabled'
            ttk.Radiobutton(f, text=f'Stage {stage} (files named {new_scenes.SLOTS[stage]}…)' + ('' if stage in free else ' - already made'),
                            variable=self.stage, value=stage, state=state).grid(row=1 + i, column=0, sticky='w', pady=2)
        ttk.Label(f, foreground='#555', wraplength=600, justify='left', text=(
            'Both behave the same. On the disc a few unused placeholder maps (511 and 531 on stage 10, 517 and 537 on '
            'stage 16) already point at them.')).grid(row=4, column=0, sticky='w', pady=(12, 0))

    def page_template(self, f):
        ttk.Label(f, text='Copy this stock stage:').grid(row=0, column=0, sticky='w')
        box = tk.Listbox(f, height=18, activestyle='none', exportselection=False);box.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=6)
        add_scrollbars(box)
        f.rowconfigure(1, weight=1)
        for stage, base, _ in self.templates:
            box.insert('end', f'Stage {stage:2d}  {self.location(stage)}  ({base})')
            if base == self.template:box.selection_set('end');box.see('end')
        def pick(_):
            if box.curselection():self.template = self.templates[box.curselection()[0]][1]
        box.bind('<<ListboxSelect>>', pick)
        ttk.Label(f, foreground='#555', wraplength=640, justify='left', text=(
            'The copy takes the scene files (scenery, collision, texture animation, sky) and the light and fog values. '
            'It uses the project\'s current version of them, so edits you made to the stock stage come along.')
            ).grid(row=2, column=0, columnspan=2, sticky='w')

    def page_battles(self, f):
        stage = self.editing if self.editing is not None else self.stage.get()
        ttk.Label(f, wraplength=640, justify='left', text=(
            f'Battles fought on stage {stage}: tick the maps to move onto the new scene (their grid, rules and opponents '
            'stay as they are; only the stage changes, in every language). You can skip this and change it later from '
            'the Welcome page.')).grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(f, text='Filter:').grid(row=1, column=0, sticky='w', pady=(8, 0))
        ttk.Entry(f, textvariable=self.filter).grid(row=1, column=1, sticky='ew', padx=(6, 0), pady=(8, 0))
        box = tk.Listbox(f, height=16, activestyle='none', selectmode='multiple', exportselection=False)
        box.grid(row=2, column=0, columnspan=2, sticky='nsew', pady=6);f.rowconfigure(2, weight=1)
        add_scrollbars(box)
        rows = new_scenes.map_list(self.project)
        self.shown = []
        def fill(*_):
            box.delete(0, 'end');self.shown = []
            text = self.filter.get().strip().lower()
            for number, title, place, on in rows:
                label = f'#{number:03d}  {title} - {place}  (stage {on}: {self.location(on)})'
                if text and text not in label.lower():continue
                self.shown.append(number);box.insert('end', label)
                if number in self.maps:box.selection_set('end')
        def pick(_):
            chosen = set(box.curselection())
            for i, number in enumerate(self.shown):
                if i in chosen:self.maps.add(number)
                else:self.maps.discard(number)
        self.filter.trace_add('write', fill);box.bind('<<ListboxSelect>>', pick);fill()

    def page_summary(self, f):
        if self.editing is not None:
            text = (f'Stage {self.editing}: {len(self.maps)} battle(s): ' + ', '.join(f'#{n}' for n in sorted(self.maps)) + '\n\n'
                    'Finish moves these maps onto the new scene; maps you unticked go back to their own stages (Undo '
                    'reverts it).')
        elif self.template is None:
            text = 'Not ready: choose a template stage'
        else:
            stage = self.stage.get()
            text = (f'New scene: stage {stage} (files {new_scenes.SLOTS[stage]}…)\n'
                    f'Copy of: {self.location(new_scenes.templates_stage(self.template))} ({self.template})\n'
                    f'Battles on it: {len(self.maps)}' + (': ' + ', '.join(f'#{n}' for n in sorted(self.maps)) if self.maps else '') + '\n\n'
                    'Finish adds it to the project (Undo removes it). It then appears in this tab as '
                    f'Scene/{new_scenes.SLOTS[stage]}n.rel for editing. Save the project and build the modpack to play it.')
        ttk.Label(f, text=text, wraplength=640, justify='left').grid(row=0, column=0, sticky='w')

    # ---- result
    def done(self):
        try:
            if self.editing is not None:
                new_scenes.move_maps(self.project, self.editing, sorted(self.maps));result = self.editing
            else:
                if self.template is None:raise FormatError('Choose a template stage')
                new_scenes.create(self.project, self.stage.get(), self.template, sorted(self.maps));result = self.stage.get()
        except FormatError as error:
            messagebox.showerror('New Scene', str(error), parent=self.window);return
        self.window.destroy()
        if self.on_done:self.on_done(result)
