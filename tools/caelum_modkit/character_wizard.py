"""New Character wizard (Characters tab tool): a character file of your own, copied from one of the game's.

Steps: welcome (this project's custom characters, with Remove), template (the game's character files by group, with a
search box and readable names where the Modkit knows them), name (the new file's name), summary (with what a server
needs for a concert). Finish stores it through new_characters.create (one Undo step). What the game and the server do
with the file is described in new_characters.
"""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import new_characters
from .formats import FormatError

STEPS = ('Welcome', 'Template', 'Name', 'Summary')
SIDEBAR = '#22344f'
ALL = 'All groups'


class CharacterWizard:
    def __init__(self, root, report, project, characters=None, on_done=None):
        if project is None:raise FormatError('Open or create a project first: a new character is part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        self.templates = new_characters.templates(report, project, characters)
        if not self.templates:raise FormatError('This disc has no character files to copy')
        self.window = window = tk.Toplevel(root)
        window.title('New Character')
        from . import uistate
        uistate.center(window, 900, 600, (760, 520));window.minsize(760, 520)
        window.columnconfigure(1, weight=1);window.rowconfigure(0, weight=1)
        side = tk.Frame(window, background=SIDEBAR, width=190);side.grid(row=0, column=0, sticky='ns');side.pack_propagate(False)
        window.columnconfigure(0, minsize=190)
        tk.Label(side, text='New Character', fg='white', bg=SIDEBAR, font=('TkDefaultFont', 13, 'bold'), anchor='w').pack(fill='x', padx=14, pady=(18, 14))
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
        self.template = None                      # the chosen template row
        self.group = tk.StringVar(value=ALL)
        self.search = tk.StringVar()
        self.name = tk.StringVar()
        self.shown = []                           # the template rows the list shows, in order
        self.step = 0
        self.show()

    # ---- navigation
    def go(self, delta):
        try:
            if delta > 0:self.check_step()
        except FormatError as error:
            messagebox.showerror('New Character', str(error), parent=self.window);return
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
        if name == 'Template' and self.template is None:
            raise FormatError('Choose the character to copy: click a row in the list')
        if name == 'Name':new_characters.check_name(self.project, self.name.get())

    # ---- pages
    def page_welcome(self, f):
        ttk.Label(f, wraplength=640, justify='left', text=(
            'A new character is a copy of one of the game\'s character files under a name of your own. You then change '
            'the copy in the Characters tab like any other character: look at it in 3D, export it to Blender (Export '
            'glTF…), bring your changed model back (Import glTF…) and replace its textures. The original stays as it is.\n\n'
            'The game does not show a new character by itself. A server can show it: a Teaserv concert names the file '
            'as its performer, and the character then appears in a lobby with one of its animations. For that, choose a '
            'character whose file holds animations (the Template list shows how many).')).grid(row=0, column=0, columnspan=3, sticky='w')
        made = new_characters.load(self.project)
        ttk.Label(f, text=f"This project's custom characters ({len(made)}):").grid(row=1, column=0, sticky='w', pady=(14, 4))
        box = tk.Listbox(f, height=6, activestyle='none', exportselection=False);box.grid(row=2, column=0, columnspan=3, sticky='nsew')
        add_scrollbars(box)
        for _, name, template in made:
            box.insert('end', f'{name}  (copy of {template})')
        def remove():
            if not box.curselection():return
            asset_id, name, _ = made[box.curselection()[0]]
            if not messagebox.askyesno('New Character', f'Remove {name} and every change made to it from the project? Undo '
                                       'brings it back.', parent=self.window):return
            try:new_characters.remove(self.project, asset_id)
            except FormatError as error:messagebox.showerror('New Character', str(error), parent=self.window);return
            if self.on_done:self.on_done(None)
            self.show()
        ttk.Button(f, text='Remove selected', command=remove).grid(row=3, column=0, sticky='w', pady=6)

    def filtered(self):
        key = next((k for k, title in new_characters.TEMPLATE_GROUPS if title == self.group.get()), None)
        query = self.search.get()
        return [t for t in self.templates if (key is None or t['group'] == key) and new_characters.matches(t, query)]

    def page_template(self, f):
        f.columnconfigure(3, weight=1);f.rowconfigure(1, weight=1)
        ttk.Label(f, text='Group:').grid(row=0, column=0, sticky='w')
        titles = [ALL] + [title for key, title in new_characters.TEMPLATE_GROUPS if any(t['group'] == key for t in self.templates)]
        group = ttk.Combobox(f, textvariable=self.group, values=titles, state='readonly', width=28)
        group.grid(row=0, column=1, sticky='w', padx=(6, 14))
        ttk.Label(f, text='Search:').grid(row=0, column=2, sticky='w')
        entry = ttk.Entry(f, textvariable=self.search);entry.grid(row=0, column=3, sticky='ew', padx=(6, 0))
        tree = ttk.Treeview(f, columns=('file', 'models', 'motions'), show='tree headings', selectmode='browse', height=12)
        tree.heading('#0', text='Name');tree.heading('file', text='File');tree.heading('models', text='Models');tree.heading('motions', text='Animations')
        tree.column('#0', width=250, stretch=True);tree.column('file', width=230, stretch=True)
        tree.column('models', width=60, anchor='e', stretch=False);tree.column('motions', width=80, anchor='e', stretch=False)
        tree.grid(row=1, column=0, columnspan=4, sticky='nsew', pady=(8, 4))
        add_scrollbars(tree)
        self.template_tree = tree
        count = ttk.Label(f, foreground='#555');count.grid(row=2, column=0, columnspan=4, sticky='w')
        def fill(*_):
            tree.delete(*tree.get_children())
            self.shown = self.filtered()
            for n, t in enumerate(self.shown):
                tree.insert('', 'end', iid=str(n), text=t['name'] or t['file'], values=(t['file'], t['models'], t['motions']))
            count.configure(text=f'{len(self.shown)} of {len(self.templates)} character files')
            if self.template is not None and self.template in self.shown:
                iid = str(self.shown.index(self.template));tree.selection_set(iid);tree.see(iid)
        def pick(_=None):
            if tree.selection():self.template = self.shown[int(tree.selection()[0])]
        tree.bind('<<TreeviewSelect>>', pick)
        tree.bind('<Double-1>', lambda _: (pick(), self.go(1)) if tree.selection() else None)
        self._fill_templates = fill
        self._traces = [(self.search, self.search.trace_add('write', fill)), (self.group, self.group.trace_add('write', fill))]
        f.bind('<Destroy>', lambda e: self._untrace() if e.widget is f else None)
        ttk.Label(f, foreground='#555', wraplength=640, justify='left', text=(
            'Type part of a name or of a file name to find a character. Names are shown where the Modkit knows them; '
            'other files are listed by their file name. "Animations" is the number of animations inside the file: a '
            'character with 0 can only stand still when a server shows it.')).grid(row=3, column=0, columnspan=4, sticky='w', pady=(6, 0))
        fill()
        entry.focus_set()

    def _untrace(self):
        for variable, token in getattr(self, '_traces', ()):
            try:variable.trace_remove('write', token)
            except tk.TclError:pass
        self._traces = []

    def page_name(self, f):
        t = self.template
        ttk.Label(f, text=f'Copy of: {t["name"] + " - " if t["name"] else ""}{t["file"]}').grid(row=0, column=0, columnspan=3, sticky='w')   # "Copy of: {0}"
        ttk.Label(f, text='Name of the new character file:').grid(row=1, column=0, sticky='w', pady=(14, 0))
        entry = ttk.Entry(f, textvariable=self.name, width=36);entry.grid(row=1, column=1, sticky='w', padx=(8, 4), pady=(14, 0))
        ttk.Label(f, text='.bml').grid(row=1, column=2, sticky='w', pady=(14, 0))
        entry.focus_set()
        ttk.Label(f, foreground='#555', wraplength=640, justify='left', text=(
            f'Use letters, digits and _ only (no spaces), at most {new_characters.NAME_MAX} characters, for example '
            'concert_singer. The name must not be the name of a file the game already has. This is the file name a '
            'server uses for the character, so keep it short and easy to type.')).grid(row=2, column=0, columnspan=3, sticky='w', pady=(12, 0))

    def page_summary(self, f):
        t = self.template
        try:path = new_characters.check_name(self.project, self.name.get())
        except FormatError:path = self.name.get().strip() + '.bml'
        # One label per sentence group: each is one text (or one {0} template) of the translation tables.
        lines = (f'New character file: {path}',
                 f'Copy of: {t["name"] + " - " if t["name"] else ""}{t["file"]}',
                 f'Models in the file: {t["models"]}',
                 f'Animations in the file: {t["motions"]}',
                 f'Animations the game loads from other files, copied in: {len(new_characters.outside_motions(self.project.report, t["id"]))}',
                 '',
                 'Finish adds it to the project (Undo removes it). It appears in the Characters tab under Custom '
                 'Characters, where you can preview, export and import it.',
                 '',
                 'To use it as a concert performer on your server: save the project and build the modpack, put the '
                 'built pack in Teaserv\'s mod list (system/caelum-modpacks.txt), and set these in the concert '
                 'extension\'s settings.',
                 f'"model": "{path}"',
                 '"motion": the name of one of its animations (the names ending in .njm in the Characters tab)',
                 '"model_part": the model\'s name, when the file holds several models')
        for row, line in enumerate(lines):
            ttk.Label(f, text=line, wraplength=640, justify='left').grid(row=row, column=0, sticky='w')

    # ---- result
    def done(self):
        try:
            asset_id = new_characters.create(self.project, self.template['id'], self.name.get())
        except FormatError as error:
            messagebox.showerror('New Character', str(error), parent=self.window);return
        self.window.destroy()
        if self.on_done:self.on_done(asset_id)
