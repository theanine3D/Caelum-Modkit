"""New Quest wizard (Quests tab tool): a step-by-step dialog that makes a new quest from an existing one. The Welcome
step picks the kind:

* Story chapter: a new chapter of the offline story from an existing chapter. Steps: side and template, name and
  number, place in the story, maps and opponents, deck characters, map flags, summary. Every choice goes to
  chapter_creator.plan; Finish adds the chapter to the project as one Undo step.
* Free Battle quest: a new battle map for the server (Teaserv / newserv Download quests and online battles,
  download_quests.py) from a disc battle map or a server map file (.mnm). Steps: template, number and languages,
  texts / kind / stage, summary. Finish adds DownloadQuests/m<number>p_<lang>.bin files (one Undo step).
"""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import chapter_creator as cc, chapter_descriptor as cd, download_quests as dq
from .formats import FormatError

STEPS = ('Welcome', 'Template', 'Name', 'Place in the story', 'Maps and opponents', 'Deck characters', 'Map flags', 'Summary')
BATTLE_STEPS = ('Welcome', 'Template', 'Number and languages', 'Texts, kind and stage', 'Summary')
OPPONENT_NAMES = [cd.character(i) for i in range(cd.ALL)] + ['ALL']
FIRST_FREE_NUMBER = 1000   # suggested numbers: above the disc's (11-999) and Teaserv's shipped maps (500-971)


class ChapterWizard:
    def __init__(self, root, report, project, on_done=None, mode='story'):
        if project is None:raise FormatError('Open or create a project first: a new quest is part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        self.window = window = tk.Toplevel(root)
        window.title('New Quest')
        from . import uistate
        uistate.center(window, 900, 620, (760, 520));window.minsize(760, 520)
        window.columnconfigure(1, weight=1);window.rowconfigure(0, weight=1)
        # left: the steps, the current one in bold
        side = tk.Frame(window, background='#22344f', width=190);side.grid(row=0, column=0, sticky='ns');side.pack_propagate(False)
        window.columnconfigure(0, minsize=190)
        tk.Label(side, text='New Quest', fg='white', bg='#22344f', font=('TkDefaultFont', 13, 'bold'), anchor='w').pack(fill='x', padx=14, pady=(18, 14))
        self.side_panel = side
        self.step_labels = []
        self.mode = tk.StringVar(value=mode)   # 'story' (New Chapter) / 'battle' (Free Battle quest, download_quests)
        self.relabel()
        self.body = ttk.Frame(window, padding=(20, 16, 20, 8));self.body.grid(row=0, column=1, sticky='nsew')
        self.body.columnconfigure(0, weight=1);self.body.rowconfigure(1, weight=1)
        self.heading = ttk.Label(self.body, font=('TkDefaultFont', 12, 'bold'));self.heading.grid(row=0, column=0, sticky='w', pady=(0, 10))
        self.content = None
        bar = ttk.Frame(window, padding=(12, 8));bar.grid(row=1, column=0, columnspan=2, sticky='ew')
        ttk.Separator(window).grid(row=1, column=0, columnspan=2, sticky='new')
        self.cancel = ttk.Button(bar, text='Cancel', command=window.destroy);self.cancel.pack(side='right')
        self.finish = ttk.Button(bar, text='Finish', command=self.done);self.finish.pack(side='right', padx=(0, 12))
        self.next = ttk.Button(bar, text='Next >', command=lambda: self.go(1));self.next.pack(side='right', padx=(0, 4))
        self.back = ttk.Button(bar, text='< Back', command=lambda: self.go(-1));self.back.pack(side='right', padx=(0, 4))
        # choices
        self.side = tk.StringVar(value='hero')
        self.template = None
        self.title = tk.StringVar()
        self.link = tk.BooleanVar(value=True)
        self.ends_story = tk.BooleanVar(value=True)
        self.link_battles = {}
        self.map_choice = {}
        self.opponent_choice = {}
        self.characters = None
        self.reset = tk.BooleanVar(value=True)
        self.plan = None
        # Free Battle quest choices
        self.battle_template = None    # ('disc', number) or ('file', label)
        self.battle_maps = None        # {lang: map bytes} of the template
        self.battle_number = tk.StringVar()
        self.battle_languages = {}
        self.battle_form = None
        self.battle_values = None
        self.step = 1 if mode == 'battle' else 0   # Battles tab: New Free Battle Quest… starts at the template
        self.show()
        window.transient(root)

    # ---- navigation ----
    def steps(self):
        return BATTLE_STEPS if self.mode.get() == 'battle' else STEPS

    def relabel(self):
        """The step list on the left for the chosen kind of quest."""
        for label in self.step_labels:label.destroy()
        self.step_labels = []
        for name in self.steps():
            label = tk.Label(self.side_panel, text=name, fg='#c9d3e3', bg='#22344f', anchor='w', font=('TkDefaultFont', 10))
            label.pack(fill='x', padx=18, pady=3);self.step_labels.append(label)

    def mode_changed(self):
        self.plan = None;self.relabel();self.show()

    def chapters(self):
        return cc.chapters(self.report, self.project, self.side.get())

    def go(self, delta):
        if delta > 0 and not self.leave():return
        self.step = max(0, min(len(self.steps()) - 1, self.step + delta))
        self.show()

    def leave(self):
        """Check the current step before moving on (False keeps the wizard on it)."""
        if self.mode.get() == 'battle':
            return self.battle_leave()
        if self.step == 1 and self.template is None:
            messagebox.showinfo('New Chapter', 'Choose the chapter to start from.', parent=self.window);return False
        if self.step == 2 and (len(self.title.get()) > 80 or any(c in self.title.get() for c in '\t')):
            messagebox.showinfo('New Chapter', 'The name is one line of at most 80 characters.', parent=self.window);return False
        if self.step == 3 and self.link.get() and not any(v.get() for v in self.link_battles.values()):
            messagebox.showinfo('New Chapter', 'Choose at least one battle that leads to the new chapter, or choose "Not linked yet".',
                                parent=self.window);return False
        return True

    def show(self):
        for i, label in enumerate(self.step_labels):
            label.configure(fg='white' if i == self.step else '#c9d3e3', font=('TkDefaultFont', 10, 'bold' if i == self.step else 'normal'))
        if self.content is not None:self.content.destroy()
        self.content = ttk.Frame(self.body);self.content.grid(row=1, column=0, sticky='nsew')
        self.content.columnconfigure(0, weight=1)
        steps = self.steps()
        self.heading.configure(text=steps[self.step])
        prefix = 'battle_page_' if self.mode.get() == 'battle' and self.step else 'page_'
        getattr(self, prefix + str(self.step))(self.content)
        self.back.state(['!disabled'] if self.step else ['disabled'])
        self.next.state(['!disabled'] if self.step < len(steps) - 1 else ['disabled'])
        self.finish.state(['!disabled'] if self.step == len(steps) - 1 and self.plan is not None else ['disabled'])

    def text(self, parent, text, row, **grid):
        label = ttk.Label(parent, text=text, justify='left', wraplength=600)
        label.grid(row=row, column=0, sticky='w', **grid)
        return label

    # ---- pages ----
    def page_0(self, f):
        self.text(f, 'This wizard makes a new quest for your project from an existing one. Which kind?', 0, pady=(0, 8))
        ttk.Radiobutton(f, text='Story chapter (offline story; played with the modpack)', value='story', variable=self.mode,
                        command=self.mode_changed).grid(row=1, column=0, sticky='w')
        ttk.Radiobutton(f, text='Free Battle quest (a battle map for the server: Download quests and online battles)', value='battle',
                        variable=self.mode, command=self.mode_changed).grid(row=2, column=0, sticky='w', pady=(2, 12))
        if self.mode.get() == 'battle':
            self.text(f, 'A Free Battle quest is a battle map: a free battle, or a quest with CPU opponents, their dialogue and '
                      'reward cards. You start from one of the disc\'s battle maps or from a server map file (.mnm, e.g. one of '
                      'Teaserv\'s download quests in system/ep3/maps), give it its own map number, names and description, and '
                      'choose its kind and stage.\n\n'
                      'It is made for the server: Teaserv / newserv list it under Download quests (and in its online battle '
                      'list) and send it to the player\'s game, so players need no modpack. Export → Download Quest (.mnm)… '
                      'writes the files for the server\'s system/ep3/maps/<category> folder; Build Modpack leaves it out.\n\n'
                      'Afterwards it is in the Quests tab under Custom download quests. Undo removes it again.', 3)
            return
        self.text(f, 'This wizard makes a new story chapter for your project from an existing chapter.\n\n'
                  'The new chapter gets its own number (the next one after the last chapter of its side) and its own files: '
                  'a chapter descriptor, the five language scripts, an NPC set and an object set, all copied from the chapter '
                  'you choose and renamed, so the original chapter stays as it is.\n\n'
                  'You decide where the story goes on to it, which battle maps and opponents it uses, which story characters '
                  'decks may use, and how the copied script treats maps an earlier chapter already played.\n\n'
                  'Afterwards the new chapter is in the Quests tab with the other chapters: edit its descriptor, script, '
                  'dialogue and placements there, like any chapter. Undo removes it again.', 3)

    # ---- Free Battle quest pages ----
    def battle_leave(self):
        if self.step == 1 and self.battle_maps is None:
            messagebox.showinfo('New Quest', 'Choose the battle map to start from.', parent=self.window);return False
        if self.step == 2:
            try:
                number = int(self.battle_number.get())
            except ValueError:
                messagebox.showinfo('New Quest', 'The map number is a whole number.', parent=self.window);return False
            problem = self.number_problem(number)
            if problem:
                messagebox.showinfo('New Quest', problem, parent=self.window);return False
            if not any(v.get() for v in self.battle_languages.values()):
                messagebox.showinfo('New Quest', 'Keep at least one language.', parent=self.window);return False
        if self.step == 3 and self.battle_form is not None:
            self.battle_values = self.battle_form.values()
        return True

    def number_problem(self, number):
        if not 1 <= number <= 999999:return 'The map number is 1-999999.'
        if number in dq.disc_numbers(self.report):return f'Map {number} is one of the disc\'s battle maps; choose another number.'
        if number in dq.project_maps(self.project):return f'This project already has download quest {number}.'
        return ''

    def free_number(self):
        taken = dq.disc_numbers(self.report) | set(dq.project_maps(self.project))
        n = FIRST_FREE_NUMBER
        while n in taken:n += 1
        return n

    def battle_page_1(self, f):
        self.text(f, 'Start from one of the disc\'s battle maps (quests with CPU opponents first, then free battles):', 0, pady=(0, 4))
        frame = ttk.Frame(f);frame.grid(row=1, column=0, sticky='nsew');f.rowconfigure(1, weight=1)
        frame.columnconfigure(0, weight=1);frame.rowconfigure(0, weight=1)
        self.battle_list = tk.Listbox(frame, exportselection=False, activestyle='none')
        bar = ttk.Scrollbar(frame, command=self.battle_list.yview);self.battle_list.configure(yscrollcommand=bar.set)
        self.battle_list.grid(row=0, column=0, sticky='nsew');bar.grid(row=0, column=1, sticky='ns')
        add_scrollbars(self.battle_list, vertical=bar)
        if not hasattr(self, 'battle_rows'):
            self.battle_rows = dq.templates(self.report)
        for label, _ in self.battle_rows:self.battle_list.insert('end', label)
        if self.battle_template and self.battle_template[0] == 'disc':
            index = next((i for i, (_, s) in enumerate(self.battle_rows) if s == self.battle_template), None)
            if index is not None:self.battle_list.selection_set(index);self.battle_list.see(index)
        self.battle_list.bind('<<ListboxSelect>>', lambda e: self.battle_selected())
        row = ttk.Frame(f);row.grid(row=2, column=0, sticky='w', pady=(8, 0))
        ttk.Button(row, text='Open Server Map File (.mnm)…', command=self.open_map_file).pack(side='left')
        self.battle_file_label = ttk.Label(row, foreground='#2a5d8f',
                                           text=self.battle_template[1] if self.battle_template and self.battle_template[0] == 'file' else '')
        self.battle_file_label.pack(side='left', padx=(10, 0))
        self.text(f, 'A server map file brings its other language files along (same name, other language letter).', 3, pady=(4, 0))

    def battle_selected(self):
        selection = self.battle_list.curselection()
        if not selection:return
        source = self.battle_rows[selection[0]][1]
        if source != self.battle_template:
            self.use_template(source, dq.disc_languages(self.report, source[1]))

    def open_map_file(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self.window, title='Server map file',
                                          filetypes=[('Server maps', '*.mnm *.mnmd *.bin *.bind'), ('All files', '*.*')])
        if not path:return
        try:
            maps = dq.read_files(dq.siblings(path))
        except (FormatError, OSError) as error:
            messagebox.showerror('New Quest', str(error), parent=self.window);return
        from pathlib import Path
        info = dq.info(maps['e' if 'e' in maps else sorted(maps)[0]])
        label = f"{Path(path).name}: map {info['number']} {info['name']} ({', '.join(dq.LANGUAGE_NAMES[l] for l in sorted(maps))})"
        self.use_template(('file', label), maps)
        self.battle_list.selection_clear(0, 'end');self.battle_file_label.configure(text=label)

    def use_template(self, source, maps):
        self.battle_template, self.battle_maps = source, maps
        keep = dq.compatible(maps)
        self.battle_languages = {lang: tk.BooleanVar(value=lang in keep) for lang in sorted(maps)}
        self.battle_form = self.battle_values = self.plan = None
        if not self.battle_number.get():self.battle_number.set(str(self.free_number()))

    def battle_page_2(self, f):
        self.text(f, 'The map number identifies the map on the server and in the player\'s game (the file the game keeps is '
                  'm<number>p_<language>.bin). It must differ from the disc\'s battle maps (11-999) and from the other maps '
                  'the server offers: Teaserv ships maps 500-971 and 765, so numbers from 1000 up are safe.', 0, pady=(0, 8))
        row = ttk.Frame(f);row.grid(row=1, column=0, sticky='w', pady=(0, 12))
        ttk.Label(row, text='Map number:').pack(side='left')
        ttk.Entry(row, textvariable=self.battle_number, width=10).pack(side='left', padx=(8, 0))
        self.text(f, 'Languages (one file each; the server sends the player the one of their game\'s language, else English):', 2, pady=(0, 4))
        box = ttk.Frame(f);box.grid(row=3, column=0, sticky='w')
        keep = dq.compatible(self.battle_maps)
        for lang, var in self.battle_languages.items():
            check = ttk.Checkbutton(box, text=dq.LANGUAGE_NAMES[lang], variable=var, command=self.languages_changed)
            check.pack(anchor='w')
            if lang not in keep:
                check.state(['disabled']);var.set(False)
        if set(self.battle_maps) - set(keep):
            self.text(f, 'Greyed languages differ from the English map outside their texts, and the server takes only one '
                      'version of each map.', 4, pady=(6, 0))

    def languages_changed(self):
        self.battle_form = self.battle_values = self.plan = None

    def chosen_maps(self):
        return {lang: d for lang, d in self.battle_maps.items() if self.battle_languages.get(lang) and self.battle_languages[lang].get()}

    def battle_page_3(self, f):
        from .download_quest_window import QuestForm
        f.rowconfigure(0, weight=1)
        self.battle_form = QuestForm(f, self.chosen_maps(), row=0)
        if self.battle_values is not None:   # back on this page: what was typed before
            texts, category, stage = self.battle_values
            self.battle_form.texts = {l: dict(t) for l, t in texts.items() if l in self.battle_form.texts}
            self.battle_form.load(self.battle_form.shown)

    def battle_page_4(self, f):
        text = tk.Text(f, wrap='word', height=18, font=('TkDefaultFont', 10));text.grid(row=0, column=0, sticky='nsew')
        f.rowconfigure(0, weight=1)
        from .i18n import tr_text
        try:
            number = int(self.battle_number.get())
            texts, category, stage = self.battle_values or (None, None, None)
            maps = dq.make(self.chosen_maps(), number, texts, category, stage)
            first = maps['e' if 'e' in maps else sorted(maps)[0]]
            i = dq.info(first, 'e' if 'e' in maps else sorted(maps)[0])
            from .download_quest_window import STAGES
            lines = [f"Free Battle quest: map {number}, {i['kind']}, stage {i['stage']} ({STAGES.get(i['stage'], 'template stage')}).",
                     f"Name: {i['name']} · Location: {i['location']}" + (f" · Quest: {i['quest_name']}" if i['quest'] else ''),
                     f"Template: {self.battle_template[1] if self.battle_template[0] == 'file' else 'disc map ' + str(self.battle_template[1])}; "
                     f"its grid, CPU decks, dialogue, rules and rewards start as the template's (Edit → Map… changes them afterwards).",
                     'Files added to the project:\n  ' + '\n  '.join(dq.path(number, lang) for lang in sorted(maps))]
            self.plan = {'kind': 'battle', 'maps': maps, 'number': number, 'lines': lines,
                         'files': [(dq.path(number, lang),) for lang in sorted(maps)]}
            text.insert('end', tr_text('\n\n'.join(lines) + '\n\nFinish adds the quest to the project (one Undo step). Then '
                                       'Export → Download Quest (.mnm)… writes it for the server.'))
        except (FormatError, ValueError) as error:
            self.plan = None
            text.insert('end', tr_text(f'The quest cannot be made with these choices:\n\n{error}\n\nGo back and change them.'))
        text.configure(state='disabled')

    def page_1(self, f):
        row = ttk.Frame(f);row.grid(row=0, column=0, sticky='w', pady=(0, 8))
        ttk.Label(row, text='Side:').pack(side='left')
        for value, name in cc.SIDES.items():
            ttk.Radiobutton(row, text=name, value=value, variable=self.side, command=self.side_changed).pack(side='left', padx=(10, 0))
        self.text(f, 'Start from this chapter (its descriptor, scripts and placements are copied):', 1, pady=(0, 4))
        frame = ttk.Frame(f);frame.grid(row=2, column=0, sticky='nsew');f.rowconfigure(2, weight=1)
        frame.columnconfigure(0, weight=1);frame.rowconfigure(0, weight=1)
        self.template_list = tk.Listbox(frame, exportselection=False, activestyle='none')
        bar = ttk.Scrollbar(frame, command=self.template_list.yview);self.template_list.configure(yscrollcommand=bar.set)
        self.template_list.grid(row=0, column=0, sticky='nsew');bar.grid(row=0, column=1, sticky='ns')
        add_scrollbars(self.template_list, vertical=bar)
        self.listed = self.chapters()
        for ch in self.listed:self.template_list.insert('end', cc.summary(ch))
        if self.template is not None:
            index = next((i for i, ch in enumerate(self.listed) if ch['number'] == self.template), None)
            if index is not None:self.template_list.selection_set(index);self.template_list.see(index)
        self.template_list.bind('<<ListboxSelect>>', lambda e: self.template_selected())

    def side_changed(self):
        self.template = None;self.reset_choices()
        self.show()

    def reset_choices(self):
        self.link_battles, self.map_choice, self.opponent_choice, self.characters, self.plan = {}, {}, {}, None, None

    def template_selected(self):
        selection = self.template_list.curselection()
        if selection:
            number = self.listed[selection[0]]['number']
            if number != self.template:
                self.template = number;self.reset_choices()

    def template_chapter(self):
        return next(ch for ch in self.chapters() if ch['number'] == self.template)

    def new_number(self):
        return self.chapters()[-1]['number'] + 1

    def page_2(self, f):
        side, number = self.side.get(), self.new_number()
        self.text(f, f'The new {cc.SIDES[side]} chapter is chapter {number}: the game finds chapters by number, one after another, '
                  'so a new chapter comes after the last one.', 0, pady=(0, 10))
        row = ttk.Frame(f);row.grid(row=1, column=0, sticky='ew', pady=(0, 10));row.columnconfigure(1, weight=1)
        ttk.Label(row, text='Name (for you; the Modkit shows it):').grid(row=0, column=0, sticky='w')
        entry = ttk.Entry(row, textvariable=self.title);entry.grid(row=0, column=1, sticky='ew', padx=(8, 0));entry.focus_set()
        name = cc.stem(side, number)
        self.text(f, 'Its files (new names, so the template chapter is not touched):\n  ' + '\n  '.join(
            [f'{cc.folder(side, number)}/{side}_{number:02d}.bin'] + [f'{cc.folder(side, number)}/{name}_{lang}.bin' for lang in cc.LANGUAGES]
            + [f'{cc.folder(side, number)}/{name}_e.dat', f'{cc.folder(side, number)}/{name}_o.dat']), 2)

    def page_3(self, f):
        last = self.chapters()[-1]
        ttk.Radiobutton(f, text=f'Continue the story after chapter {last["number"]} (the current last chapter)', value=True,
                        variable=self.link, command=self.show).grid(row=0, column=0, sticky='w')
        box = ttk.Frame(f, padding=(26, 4, 0, 8));box.grid(row=1, column=0, sticky='ew')
        battles = last['descriptor'].get('battles', [])
        if not self.link_battles:
            self.link_battles = {i: tk.BooleanVar(value=b['result'] == 2) for i, b in enumerate(battles)}
        ttk.Label(box, text=f'Winning these battles of chapter {last["number"]} leads to the new chapter (their result becomes NEXT):').grid(row=0, column=0, sticky='w')
        for i, b in enumerate(battles):
            check = ttk.Checkbutton(box, variable=self.link_battles[i], text=f'battle {i}: map {self.map_text(b["map"])} vs {cd.character(b["opponent"])} '
                                    f'(now {cd.RESULTS.get(b["result"], b["result"])})')
            check.grid(row=i + 1, column=0, sticky='w')
            if not self.link.get():check.state(['disabled'])
        ttk.Radiobutton(f, text='Not linked yet (nothing leads to the new chapter; link it later in the Chapter window)', value=False,
                        variable=self.link, command=self.show).grid(row=2, column=0, sticky='w')
        ttk.Checkbutton(f, variable=self.ends_story, text='The new chapter ends the story (its battles that went on to the next chapter end it instead)'
                        ).grid(row=3, column=0, sticky='w', pady=(14, 0))

    def map_places(self):
        """{map number: 'title, place'}: the battle's name and the place it is fought (its stage's location,
        stages.map_rows: the project's current stage, so a map moved to a new scene says so)."""
        if getattr(self, '_places', None) is None:
            from . import stages
            try:
                self._places = stages.map_places(self.report, self.project)
            except Exception:   # no map index on this disc: numbers only
                self._places = {}
        return self._places

    def map_text(self, m):
        place = self.map_places().get(m)
        return f'{m} ({place})' if place else str(m)

    def available_maps(self):
        maps = cc.all_maps(self.report, self.project);places = self.map_places()
        return {m: f'{m}: {places[m]}  ({", ".join(f"{cc.SIDES[s][0]}{n}" for s, n in where[:4])})' if m in places
                else f'{m} ({", ".join(f"{cc.SIDES[s][0]}{n}" for s, n in where[:4])})' for m, where in sorted(maps.items())}

    def page_4(self, f):
        template = self.template_chapter()['descriptor']
        maps = self.available_maps();labels = list(maps.values());by_label = {v: k for k, v in maps.items()}
        self.text(f, 'Battle maps: keep the template\'s or pick other battle maps of the game (H = Hunters chapter, A = Arkz chapter '
                  'that plays it). The scripts\' map flags follow the new numbers.', 0, pady=(0, 6))
        grid = ttk.Frame(f);grid.grid(row=1, column=0, sticky='w')
        for row, m in enumerate(template['maps']):
            ttk.Label(grid, text=f'Map {self.map_text(m["map"])} ->').grid(row=row, column=0, sticky='w', pady=2)
            var = self.map_choice.setdefault(m['map'], tk.StringVar(value=maps.get(m['map'], str(m['map']))))
            combo = ttk.Combobox(grid, textvariable=var, values=labels, state='readonly', width=58);combo.grid(row=row, column=1, sticky='w', padx=6)
        self.map_lookup = by_label
        self.text(f, 'Opponents:', 2, pady=(12, 4))
        battles = ttk.Frame(f);battles.grid(row=3, column=0, sticky='w')
        for i, b in enumerate(template['battles']):
            ttk.Label(battles, text=f'Battle {i} on map {self.map_text(b["map"])}:').grid(row=i, column=0, sticky='w', pady=1)
            var = self.opponent_choice.setdefault(i, tk.StringVar(value=OPPONENT_NAMES[b['opponent']]))
            ttk.Combobox(battles, textvariable=var, values=OPPONENT_NAMES, state='readonly', width=16).grid(row=i, column=1, sticky='w', padx=6)

    def page_5(self, f):
        template = self.template_chapter()['descriptor']
        if self.characters is None:
            chosen = {c['character'] for c in template['characters']}
            self.characters = [tk.BooleanVar(value=i in chosen) for i in range(cd.ALL)]
        self.text(f, 'Story characters a deck may use in this chapter (the chapter reward unlocks them, flag 6000+n):', 0, pady=(0, 6))
        grid = ttk.Frame(f);grid.grid(row=1, column=0, sticky='w')
        for i in range(cd.ALL):
            ttk.Checkbutton(grid, text=cd.character(i), variable=self.characters[i]).grid(row=i % 14, column=i // 14, sticky='w', padx=(0, 18))

    def page_6(self, f):
        self.text(f, 'The game keeps "offered", "played" and "won" flags per battle map (2000, 3000 and 4000 + map), not per chapter, '
                  'and chapter scripts test them. When this chapter plays maps another chapter already played, those flags are '
                  'already set when the player gets here, and the copied script may act as if its battles were done.', 0, pady=(0, 10))
        ttk.Checkbutton(f, variable=self.reset, text='Clear those maps\' flags once, when the player first enters the chapter (recommended)'
                        ).grid(row=1, column=0, sticky='w')
        self.text(f, 'The script gets a few lines at its start (label 0) guarded by a chapter flag that no other part of it uses; '
                  'the game clears chapter flags at every chapter start.', 2, pady=(10, 0))

    def choices(self):
        template = self.template_chapter()['descriptor']
        mapping = {}
        for m in template['maps']:
            var = self.map_choice.get(m['map'])
            mapping[m['map']] = self.map_lookup.get(var.get(), m['map']) if var is not None and hasattr(self, 'map_lookup') else m['map']
        opponents = {i: OPPONENT_NAMES.index(var.get()) for i, var in self.opponent_choice.items()}
        characters = [i for i, var in enumerate(self.characters) if var.get()] if self.characters is not None else None
        links = [i for i, var in self.link_battles.items() if var.get()] if self.link_battles else None
        return dict(side=self.side.get(), template=self.template, title=self.title.get().strip(), map_mapping=mapping,
                    opponents=opponents, characters=characters, link=self.link.get(), link_battles=links,
                    ends_story=self.ends_story.get(), reset_map_flags=self.reset.get())

    def page_7(self, f):
        text = tk.Text(f, wrap='word', height=18, font=('TkDefaultFont', 10));text.grid(row=0, column=0, sticky='nsew')
        f.rowconfigure(0, weight=1)
        try:
            c = self.choices()
            self.plan = cc.plan(self.report, self.project, c.pop('side'), c.pop('template'), **c)
            from .i18n import tr_text   # the interface language (Language menu)
            text.insert('end', tr_text('\n\n'.join(self.plan['lines']) + '\n\nFinish adds the chapter to the project (one Undo step). '
                        'Save the project and build the modpack to play it.'))
        except FormatError as error:
            self.plan = None
            from .i18n import tr_text
            text.insert('end', tr_text(f'The chapter cannot be made with these choices:\n\n{error}\n\nGo back and change them.'))
        text.configure(state='disabled')

    def done(self):
        if self.plan is None:return
        try:
            if self.plan.get('kind') == 'battle':
                asset_id = dq.add(self.project, self.plan['maps'])[0]
            else:
                asset_id = cc.create(self.project, self.plan)
        except FormatError as error:
            messagebox.showerror('New Quest', str(error), parent=self.window);return
        self.window.destroy()
        if self.on_done:self.on_done(asset_id, self.plan)
