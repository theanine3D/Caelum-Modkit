"""New NPC wizard (NPCs tab tool): a step-by-step dialog that makes a new NPC in one of the free NPC slots.

Steps: welcome, model to start from (an unused NPC, a copy of an existing NPC, or a GLB), name and slot (motion
style picks the slot group), placement (optional: one copy in a chapter or city NPC set), summary. Every choice
goes to npc_pool.plan; Finish applies it as one Undo step.
"""

from .scroll_frame import add_scrollbars
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from . import npc_pool as pool, quest_sets as qs
from .formats import FormatError

STEPS = ('Welcome', 'Model', 'Name and slot', 'Placement', 'Summary')
SIDEBAR = '#22344f'


class NpcWizard:
    def __init__(self, root, report, project, characters, on_done=None, show_source=None):
        if project is None:raise FormatError('Open or create a project first: a new NPC is part of a project')
        self.report, self.project, self.characters = report, project, characters
        self.on_done, self.show_source = on_done, show_source
        self.states = pool.status(report, project, characters)
        if not any(state == 'free' for _, state, _ in self.states):
            raise FormatError('All 21 free NPC slots are in use in this project (Undo or restore a new NPC to free one)')
        self.window = window = tk.Toplevel(root)
        window.title('New NPC')
        from . import uistate
        uistate.center(window, 880, 600, (760, 520));window.minsize(760, 520)
        window.columnconfigure(1, weight=1);window.rowconfigure(0, weight=1)
        side = tk.Frame(window, background=SIDEBAR, width=190);side.grid(row=0, column=0, sticky='ns');side.pack_propagate(False)
        window.columnconfigure(0, minsize=190)
        tk.Label(side, text='New NPC', fg='white', bg=SIDEBAR, font=('TkDefaultFont', 13, 'bold'), anchor='w').pack(fill='x', padx=14, pady=(18, 14))
        self.step_labels = []
        for name in STEPS:
            label = tk.Label(side, text=name, fg='#c9d3e3', bg=SIDEBAR, anchor='w', font=('TkDefaultFont', 10))
            label.pack(fill='x', padx=18, pady=3);self.step_labels.append(label)
        self.body = ttk.Frame(window, padding=(20, 16, 20, 8));self.body.grid(row=0, column=1, sticky='nsew')
        self.body.columnconfigure(0, weight=1);self.body.rowconfigure(1, weight=1)
        self.heading = ttk.Label(self.body, font=('TkDefaultFont', 12, 'bold'));self.heading.grid(row=0, column=0, sticky='w', pady=(0, 10))
        self.content = None
        ttk.Separator(window).grid(row=1, column=0, columnspan=2, sticky='new')
        bar = ttk.Frame(window, padding=(12, 8));bar.grid(row=1, column=0, columnspan=2, sticky='ew')
        self.cancel = ttk.Button(bar, text='Cancel', command=window.destroy);self.cancel.pack(side='right')
        self.finish = ttk.Button(bar, text='Finish', command=self.done);self.finish.pack(side='right', padx=(0, 12))
        self.next = ttk.Button(bar, text='Next >', command=lambda: self.go(1));self.next.pack(side='right', padx=(0, 4))
        self.back = ttk.Button(bar, text='< Back', command=lambda: self.go(-1));self.back.pack(side='right', padx=(0, 4))
        # choices
        self.source_kind = tk.StringVar(value='npc')        # 'npc' or 'glb'
        self.source = None                                   # field_npcs index
        self.glb_path = tk.StringVar()
        self.name = tk.StringVar()
        self.group = tk.StringVar(value='A')
        self.slot = tk.StringVar()
        self.place = tk.BooleanVar(value=True)
        self.place_set = tk.StringVar()
        self.place_near = tk.StringVar()
        self.label = tk.StringVar(value='0')
        self.plan = None
        self.step = 0
        self.listed_sources = pool.sources(characters)
        self.show()
        window.transient(root)

    # ---- navigation ----
    def go(self, delta):
        if delta > 0 and not self.leave():return
        self.step = max(0, min(len(STEPS) - 1, self.step + delta))
        self.show()

    def leave(self):
        if self.step == 1:
            if self.source_kind.get() == 'npc' and self.source is None:
                messagebox.showinfo('New NPC', 'Choose the NPC model to start from.', parent=self.window);return False
            if self.source_kind.get() == 'glb' and not Path(self.glb_path.get()).is_file():
                messagebox.showinfo('New NPC', 'Choose a .glb file with Browse.', parent=self.window);return False
        if self.step == 2:
            name = self.name.get().strip()
            if not name or len(name) > 40:
                messagebox.showinfo('New NPC', 'Give the NPC a name (one line, at most 40 characters).', parent=self.window);return False
            if self.slot_type() is None:
                messagebox.showinfo('New NPC', 'No free slot plays these motions; choose other motions.', parent=self.window);return False
        if self.step == 3 and self.place.get():
            try:int(self.label.get())
            except ValueError:
                messagebox.showinfo('New NPC', 'The message label is a whole number (0 = says nothing).', parent=self.window);return False
            if self.chosen_set() is None:
                messagebox.showinfo('New NPC', 'Choose the NPC set to place it in, or untick "Place it now".', parent=self.window);return False
        return True

    def show(self):
        for i, label in enumerate(self.step_labels):
            label.configure(fg='white' if i == self.step else '#c9d3e3', font=('TkDefaultFont', 10, 'bold' if i == self.step else 'normal'))
        if self.content is not None:self.content.destroy()
        self.content = ttk.Frame(self.body);self.content.grid(row=1, column=0, sticky='nsew')
        self.content.columnconfigure(0, weight=1)
        self.heading.configure(text=STEPS[self.step])
        getattr(self, 'page_' + str(self.step))(self.content)
        self.back.state(['!disabled'] if self.step else ['disabled'])
        self.next.state(['!disabled'] if self.step < len(STEPS) - 1 else ['disabled'])
        self.finish.state(['!disabled'] if self.step == len(STEPS) - 1 and self.plan is not None else ['disabled'])

    def text(self, parent, text, row, **grid):
        label = ttk.Label(parent, text=text, justify='left', wraplength=600)
        label.grid(row=row, column=0, sticky='w', **grid)
        return label

    # ---- pages ----
    def page_0(self, f):
        free = sum(1 for _, state, _ in self.states if state == 'free')
        self.text(f, 'This wizard adds an NPC that the original game never shows, through your modpack alone.\n\n'
                  'The game can only spawn NPC classes from its own table, but 21 of the city\'s NPC classes are placed by no '
                  'quest on the disc: the free NPC slots. A new NPC takes one of them. Its model and textures are written into '
                  'that slot\'s own files (the game loads them in every city anyway), it gets a name of your choice, and it is '
                  'placed in quests like any NPC. The original NPCs stay as they are.\n\n'
                  'Start from one of the 35 unused NPC models on the disc (never shown by the game), from a copy of an existing '
                  'NPC, or from your own model (a .glb skinned to an exported NPC skeleton). All of them share the town NPC '
                  'skeleton, so the NPC walks and idles with the slot\'s motions.\n\n'
                  f'Free slots in this project: {free} of 21. Afterwards the NPC is in the NPCs tab under New NPCs: export, edit '
                  'and import it like any NPC, place more copies with the Placements editor. Undo removes it again.', 0)

    def page_1(self, f):
        ttk.Radiobutton(f, text='Start from an NPC model on the disc (unused NPCs first):', value='npc', variable=self.source_kind,
                        command=self.show).grid(row=0, column=0, sticky='w')
        frame = ttk.Frame(f, padding=(22, 4, 0, 6));frame.grid(row=1, column=0, sticky='nsew');f.rowconfigure(1, weight=1)
        frame.columnconfigure(0, weight=1);frame.rowconfigure(0, weight=1)
        self.source_list = tk.Listbox(frame, exportselection=False, activestyle='none', height=14)
        bar = ttk.Scrollbar(frame, command=self.source_list.yview);self.source_list.configure(yscrollcommand=bar.set)
        self.source_list.grid(row=0, column=0, sticky='nsew');bar.grid(row=0, column=1, sticky='ns')
        add_scrollbars(self.source_list, vertical=bar)
        for _, label in self.listed_sources:self.source_list.insert('end', label)
        if self.source is not None:
            at = next((i for i, (index, _) in enumerate(self.listed_sources) if index == self.source), None)
            if at is not None:self.source_list.selection_set(at);self.source_list.see(at)
        self.source_list.bind('<<ListboxSelect>>', lambda e: self.source_selected())
        if self.source_kind.get() != 'npc':self.source_list.configure(state='disabled')
        self.text(frame, 'Selecting one shows it in the NPCs tab preview.', 1, pady=(4, 0))
        ttk.Radiobutton(f, text='Start from my own model (.glb skinned to an NPC skeleton exported by the Modkit):', value='glb',
                        variable=self.source_kind, command=self.show).grid(row=2, column=0, sticky='w', pady=(6, 0))
        row = ttk.Frame(f, padding=(22, 4, 0, 0));row.grid(row=3, column=0, sticky='ew');row.columnconfigure(0, weight=1)
        entry = ttk.Entry(row, textvariable=self.glb_path);entry.grid(row=0, column=0, sticky='ew')
        browse = ttk.Button(row, text='Browse…', command=self.browse);browse.grid(row=0, column=1, padx=(6, 0))
        if self.source_kind.get() != 'glb':entry.state(['disabled']);browse.state(['disabled'])

    def browse(self):
        path = filedialog.askopenfilename(parent=self.window, title='Model for the new NPC', filetypes=[('glTF binary', '*.glb')])
        if path:self.glb_path.set(path)

    def source_selected(self):
        selection = self.source_list.curselection()
        if not selection:return
        index = self.listed_sources[selection[0]][0]
        if index != self.source:
            self.source = index;self.plan = None
            self.group.set(pool.default_group(self.characters, index))
            if not self.name.get().strip():
                self.name.set(self.characters['field_npcs'][index]['name'].split(': ', 1)[-1][:40])
        if self.show_source:self.show_source(index)

    def free_slots(self, group=None):
        return [s for s, state, _ in self.states if state == 'free' and (group is None or s['group'] == group)]

    def source_kind_of_model(self):
        if self.source_kind.get() == 'npc' and self.source is not None:return self.characters['field_npcs'][self.source]['kind']
        return None

    def slot_type(self):
        chosen = self.slot.get()
        for s in self.free_slots(self.group.get()):
            if self.slot_label(s) == chosen:return s['type']
        return None

    @staticmethod
    def slot_label(s):
        return f'{s["label"]} (type {s["type"]}, {s["kind"].upper()} model)'

    def page_2(self, f):
        row = ttk.Frame(f);row.grid(row=0, column=0, sticky='ew', pady=(0, 10));row.columnconfigure(1, weight=1)
        ttk.Label(row, text='Name (shown by the Modkit; the game shows no NPC names):').grid(row=0, column=0, sticky='w')
        entry = ttk.Entry(row, textvariable=self.name, width=34);entry.grid(row=0, column=1, sticky='w', padx=(8, 0));entry.focus_set()
        self.text(f, 'Motions: the slot decides which town NPC motions the NPC plays (idle, walk, talk). Pick what suits the body:', 1, pady=(4, 2))
        motions = ttk.Frame(f, padding=(22, 0, 0, 6));motions.grid(row=2, column=0, sticky='w')
        for value, label in pool.GROUP_NAMES.items():
            count = len(self.free_slots(value))
            button = ttk.Radiobutton(motions, text=f'{label} ({count} free slot{"s" if count != 1 else ""})', value=value,
                                     variable=self.group, command=self.group_changed)
            button.pack(side='left', padx=(0, 16))
            if not count:button.state(['disabled'])
        self.text(f, 'Slot (the NPC class it takes; a slot of the same model form as the source keeps it byte for byte, '
                  'another form converts it):', 3, pady=(6, 2))
        self.slot_combo = ttk.Combobox(f, textvariable=self.slot, state='readonly', width=60)
        self.slot_combo.grid(row=4, column=0, sticky='w', padx=(22, 0))
        self.group_changed(keep=True)
        taken = [(s, text) for s, state, text in self.states if state != 'free']
        if taken:
            self.text(f, 'Not free in this project: ' + '; '.join(f'{s["label"]} ({text})' for s, text in taken), 5, pady=(12, 0))

    def group_changed(self, keep=False):
        free = self.free_slots(self.group.get())
        labels = [self.slot_label(s) for s in free]
        self.slot_combo.configure(values=labels)
        if not (keep and self.slot.get() in labels):
            best = pool.pick_slot(self.states, self.group.get(), self.source_kind_of_model())
            self.slot.set(self.slot_label(best) if best else '')
        self.plan = None

    def npc_sets(self):
        """[(label, asset id)] of the NPC sets that use the city NPC table (story chapters, free-battle city)."""
        if not hasattr(self, '_sets'):
            from .npc_links import place_name
            from .scene_import import Reader
            reader = Reader(self.report, self.project);out = []
            for a in self.report['assets']:
                if not qs.is_set(a) or qs.kind_of(a['name']) != qs.NPC:continue
                if self.project.is_new_file(a['id']) and not self.project.new_file_present(a['id']):continue
                try:records = qs.parse(reader.read(a['id']), qs.NPC)
                except Exception:continue
                if not records or qs.area_of(a['name'], qs.NPC, {r['type'] for r in records}) != pool.AREA:continue
                out.append((f'{place_name(a["name"])}  ({a["name"].rsplit("/", 1)[-1]})', a['id'], records))
            self._sets = out
        return self._sets

    def chosen_set(self):
        return next((s for s in self.npc_sets() if s[0] == self.place_set.get()), None)

    def page_3(self, f):
        ttk.Checkbutton(f, text='Place it now (one copy; more copies and exact positions in the Placements editor)', variable=self.place,
                        command=self.show).grid(row=0, column=0, sticky='w')
        box = ttk.Frame(f, padding=(22, 8, 0, 0));box.grid(row=1, column=0, sticky='ew');box.columnconfigure(1, weight=1)
        sets = self.npc_sets()
        ttk.Label(box, text='NPC set:').grid(row=0, column=0, sticky='w', pady=3)
        set_combo = ttk.Combobox(box, textvariable=self.place_set, values=[s[0] for s in sets], state='readonly', width=58)
        set_combo.grid(row=0, column=1, sticky='w', padx=6)
        if not self.place_set.get() and sets:self.place_set.set(sets[0][0])
        ttk.Label(box, text='Next to:').grid(row=1, column=0, sticky='w', pady=3)
        near_combo = ttk.Combobox(box, textvariable=self.place_near, state='readonly', width=58)
        near_combo.grid(row=1, column=1, sticky='w', padx=6)
        def fill(_=None):
            chosen = self.chosen_set()
            rows = [f'#{r["index"]} {qs.friendly(qs.class_of(qs.NPC, pool.AREA, r["type"]), r["type"])} at '
                    f'({r["pos"][0]:.0f}, {r["pos"][1]:.0f}, {r["pos"][2]:.0f})' for r in (chosen[2] if chosen else [])]
            near_combo.configure(values=rows)
            if self.place_near.get() not in rows:self.place_near.set(rows[0] if rows else '')
            self.plan = None
        set_combo.bind('<<ComboboxSelected>>', fill);fill()
        ttk.Label(box, text='Message label:').grid(row=2, column=0, sticky='w', pady=3)
        ttk.Entry(box, textvariable=self.label, width=10).grid(row=2, column=1, sticky='w', padx=6)
        self.text(box, 'The script label the NPC runs when spoken to (WORK 5); 0 = it says nothing. Write its lines with the '
                  'chapter\'s Script / Dialogue editors. The NPC stands 0.75 m beside the chosen NPC, turned the same way.', 3, pady=(6, 0))
        if not self.place.get():
            for child in box.winfo_children():
                try:child.state(['disabled'])
                except tk.TclError:pass

    def choices(self):
        placement = None
        if self.place.get():
            chosen = self.chosen_set()
            near = int(self.place_near.get().split(' ', 1)[0][1:]) if self.place_near.get().startswith('#') else 0
            placement = {'set': chosen[1], 'near': near, 'label': int(self.label.get())}
        glb = Path(self.glb_path.get()).read_bytes() if self.source_kind.get() == 'glb' else None
        return dict(slot_type=self.slot_type(), name=self.name.get().strip(), source=self.source if glb is None else None,
                    glb=glb, placement=placement)

    def page_4(self, f):
        text = tk.Text(f, wrap='word', height=18, font=('TkDefaultFont', 10));text.grid(row=0, column=0, sticky='nsew')
        f.rowconfigure(0, weight=1)
        try:
            self.window.configure(cursor='watch');self.window.update_idletasks()
            self.plan = pool.plan(self.report, self.project, self.characters, **self.choices())
            notes = ''.join('\nNote: ' + n for n in self.plan['notes'])
            from .i18n import tr_text   # the interface language (Language menu)
            text.insert('end', tr_text('\n\n'.join(self.plan['lines']) + notes + '\n\nFinish adds the NPC to the project (one Undo step). '
                        'Save the project and build the modpack to see it in game.'))
        except (FormatError, OSError) as error:
            self.plan = None
            from .i18n import tr_text
            text.insert('end', tr_text(f'The NPC cannot be made with these choices:\n\n{error}\n\nGo back and change them.'))
        finally:
            self.window.configure(cursor='')
        text.configure(state='disabled')

    def done(self):
        if self.plan is None:return
        try:
            pool.apply(self.project, self.plan)
        except FormatError as error:
            messagebox.showerror('New NPC', str(error), parent=self.window);return
        self.window.destroy()
        if self.on_done:self.on_done(self.plan)
