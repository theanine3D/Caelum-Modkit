"""New Lobby wizard (Scenes tab tool): an online card lobby after the game's 20, from a stock card lobby.

Steps: welcome (this project's new lobbies, with Rename and Remove), template (card lobby 01-05 to copy), name (the
teleporter menu text; the lobby number is the next free one from 20), summary (with the line the server needs).
Finish stores it through new_lobbies.create (one Undo step). Everything Caelum and the server need is described in
new_lobbies.
"""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from . import new_lobbies
from .formats import FormatError

STEPS = ('Welcome', 'Template', 'Name', 'Summary')
SIDEBAR = '#22344f'


class LobbyWizard:
    def __init__(self, root, report, project, on_done=None):
        if project is None:raise FormatError('Open or create a project first: a new lobby is part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        self.templates = new_lobbies.templates(report)
        if not self.templates:raise FormatError('This disc has no card lobby scenes to copy')
        self.window = window = tk.Toplevel(root)
        window.title('New Lobby')
        from . import uistate
        uistate.center(window, 860, 560, (740, 500));window.minsize(740, 500)
        window.columnconfigure(1, weight=1);window.rowconfigure(0, weight=1)
        side = tk.Frame(window, background=SIDEBAR, width=190);side.grid(row=0, column=0, sticky='ns');side.pack_propagate(False)
        window.columnconfigure(0, minsize=190)
        tk.Label(side, text='New Lobby', fg='white', bg=SIDEBAR, font=('TkDefaultFont', 13, 'bold'), anchor='w').pack(fill='x', padx=14, pady=(18, 14))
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
        self.template = self.templates[0][0]
        self.number = new_lobbies.free_number(project)
        self.name = tk.StringVar(value=new_lobbies.default_name(self.number) if self.number else '')
        self.step = 0
        self.show()

    # ---- navigation
    def go(self, delta):
        try:
            if delta > 0:self.check_step()
        except FormatError as error:
            messagebox.showerror('New Lobby', str(error), parent=self.window);return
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

    def check_step(self):
        name = STEPS[self.step]
        if name == 'Welcome' and self.number is None:
            raise FormatError(f'This project already uses every lobby number up to {new_lobbies.LAST}')
        if name == 'Name':new_lobbies.check_name(self.name.get())

    def refresh_number(self):
        self.number = new_lobbies.free_number(self.project)
        if self.number and (not self.name.get().strip() or self.name.get().startswith('LOBBY-CARD')):
            self.name.set(new_lobbies.default_name(self.number))

    # ---- pages
    def page_welcome(self, f):
        ttk.Label(f, wraplength=600, justify='left', text=(
            'A new lobby is an online card lobby after the game\'s 20. It starts as a copy of a stock card lobby\'s scene '
            '(scenery, collision, sky, texture animation) and you then change it like any scene in this tab. It has its own '
            'teleporter row and room banner (C6, C7, ...), and plays like a card lobby: the card-lobby menu and music, the '
            'template lobby\'s counters, tables and teleporters.\n\n'
            'Players see it only on a server that lists it. On Teaserv: put the modpack in system/caelum-modpacks.txt and '
            'the lobby\'s line in system/caelum-lobbies.txt (the Summary and the Custom Lobbies row show it). Other '
            'servers and the stock game see the usual 20 lobbies.')).grid(row=0, column=0, columnspan=3, sticky='w')
        made = new_lobbies.load(self.project)
        ttk.Label(f, text=f"This project's new lobbies ({len(made)}):").grid(row=1, column=0, sticky='w', pady=(14, 4))
        box = tk.Listbox(f, height=6, activestyle='none', exportselection=False);box.grid(row=2, column=0, columnspan=3, sticky='nsew')
        add_scrollbars(box)
        numbers = sorted(made)
        for number in numbers:
            stem, base, name = made[number]
            box.insert('end', f'Lobby {number}: {name}  ({stem}, copy of card lobby {base - 14:02d})')
        def chosen():
            return numbers[box.curselection()[0]] if box.curselection() else None
        def remove():
            number = chosen()
            if number is None:return
            if not messagebox.askyesno('New Lobby', f'Remove lobby {number} and its scene files from the project? Undo '
                                       'brings it back.', parent=self.window):return
            try:new_lobbies.remove(self.project, number)
            except FormatError as error:messagebox.showerror('New Lobby', str(error), parent=self.window);return
            if self.on_done:self.on_done(None)
            self.refresh_number();self.show()
        def rename():
            number = chosen()
            if number is None:return
            name = simpledialog.askstring('New Lobby', f'Teleporter name of lobby {number}:', initialvalue=made[number][2],
                                          parent=self.window)
            if name is None:return
            try:new_lobbies.rename(self.project, number, name)
            except FormatError as error:messagebox.showerror('New Lobby', str(error), parent=self.window);return
            if self.on_done:self.on_done(None)
            self.show()
        ttk.Button(f, text='Rename selected…', command=rename).grid(row=3, column=0, sticky='w', pady=6)
        ttk.Button(f, text='Remove selected', command=remove).grid(row=3, column=1, sticky='w', pady=6, padx=6)

    def page_template(self, f):
        ttk.Label(f, text='Copy this card lobby:').grid(row=0, column=0, sticky='w')
        box = tk.Listbox(f, height=6, activestyle='none', exportselection=False);box.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=6)
        add_scrollbars(box)
        for m, base, label in self.templates:
            box.insert('end', f'{label}  ({base}, map {m})')
            if m == self.template:box.selection_set('end')
        def pick(_):
            if box.curselection():self.template = self.templates[box.curselection()[0]][0]
        box.bind('<<ListboxSelect>>', pick)
        ttk.Label(f, foreground='#555', wraplength=600, justify='left', text=(
            "The copy includes the scene and its objects, using the project's current edits. Edit the new lobby's objects and warps in Quests → Placement sets. Only the five Episode III card lobbies can be copied.")
            ).grid(row=2, column=0, columnspan=2, sticky='w')

    def page_name(self, f):
        ttk.Label(f, text=f'Lobby number: {self.number}  (scene files {new_lobbies.stem_of(self.number)}…, room banner C{self.number - 14})'
                  ).grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(f, text='Teleporter menu name:').grid(row=1, column=0, sticky='w', pady=(12, 0))
        entry = ttk.Entry(f, textvariable=self.name, width=40);entry.grid(row=1, column=1, sticky='w', padx=(8, 0), pady=(12, 0))
        entry.focus_set()
        ttk.Label(f, foreground='#555', wraplength=600, justify='left', text=(
            f'Up to {new_lobbies.NAME_MAX} plain characters. The stock rows are upper case (LOBBY-CARD05), so upper case fits '
            'the menu best. The row comes right after LOBBY-CARD05. The number is the next free one: the server lists '
            'its lobbies by number without gaps.')).grid(row=2, column=0, columnspan=2, sticky='w', pady=(12, 0))

    def page_summary(self, f):
        name = self.name.get().strip()
        base = new_lobbies.TEMPLATES[self.template]
        text = (f'New lobby {self.number}: {name}\n'
                f'Copy of: card lobby {self.template - 14:02d} ({base})\n'
                f'Scene files: Scene/{new_lobbies.stem_of(self.number)}n.rel and its companions\n\n'
                'Finish adds it to the project (Undo removes it). It appears under Lobby scenes > Custom Lobbies for '
                'editing. Save the project and build the modpack, then on the server:\n'
                '  - Teaserv system/caelum-modpacks.txt: the built pack (SHA-256 and download address)\n'
                f'  - Teaserv system/caelum-lobbies.txt: the line "{self.number} {name}"')
        ttk.Label(f, text=text, wraplength=600, justify='left').grid(row=0, column=0, sticky='w')

    # ---- result
    def done(self):
        try:
            number = new_lobbies.create(self.project, self.template, self.name.get(), self.number)
        except FormatError as error:
            messagebox.showerror('New Lobby', str(error), parent=self.window);return
        self.window.destroy()
        if self.on_done:self.on_done(number)
