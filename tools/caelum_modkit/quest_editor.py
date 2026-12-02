"""Edit Placements window: the NPCs or objects of one placement set as a table, with a form for the selected one.

Changes stay in the window until Save to Project, which stores the whole set as one Undo step
(quest_sets.apply). Positions are game units (10 per metre); facing is degrees around the vertical axis.
"""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import quest_sets as qs
from .formats import FormatError


class PlacementEditor:
    FORM_WIDTH = 440          # pixels; labels wrap at LABEL_WRAP so every field name stays inside the window
    LABEL_WRAP = 200

    def __init__(self, root, project, asset_id, on_change, show_script=None, select=None, open_npc=None, section=None,
                 open_prop=None):
        from .scene_import import Reader
        from . import quest_dat
        self.project, self.asset_id, self.on_change, self.show_script = project, asset_id, on_change, show_script
        self.open_npc, self.open_prop = open_npc, open_prop   # NPCs tab (field NPC index) / Props tab (model asset id)
        self.asset = project.report['assets'][asset_id]
        self.dat = quest_dat.is_quest_dat(self.asset)   # an Episode I&II quest file: one section at a time (quest_dat)
        if self.dat:
            self.dat_original = Reader(project.report, project).read(asset_id)
            self.dat_sections = quest_dat.parse(self.dat_original)
            self.episode = quest_dat.episode(self.dat_sections)
            self.dat_rows = quest_dat.editable_sections(self.dat_original)
            if not self.dat_rows:raise FormatError('This quest file has no object or enemy sections')
            self.section_records = {}
            self.load_section(section if section in [row[0] for row in self.dat_rows] else self.dat_rows[0][0])
        else:
            self.kind = qs.kind_of(self.asset['name'])
            self.original = Reader(project.report, project).read(asset_id)
            self.records = qs.parse(self.original, self.kind)
            self.area = qs.area_of(self.asset['name'], self.kind, {r['type'] for r in self.records}, project.report)
            self.choices = qs.type_choices(self.kind, self.area)
        self.window = window = tk.Toplevel(root)
        window.title('Placements: ' + self.asset['name'])
        from . import uistate
        uistate.center(window, 1180, 640, (900, 480))
        window.minsize(860, 420)
        what = 'NPCs' if self.kind == qs.NPC else 'objects'
        self.heading = tk.StringVar()
        ttk.Label(window, textvariable=self.heading, padding=(10, 8, 10, 2)).pack(anchor='w', fill='x')
        hint = ttk.Label(window, padding=(10, 0, 10, 6), foreground='#555', justify='left',
                         text=f'Positions in game units (10 = 1 m). Facing in degrees. Edit the selected {what[:-1]} on the right and press Apply; '
                              'Save to Project stores the whole set as one Undo step. For moving many at once, use Export: Placements GLB… in Blender.')
        hint.pack(anchor='w', fill='x')
        window.bind('<Configure>', lambda e: hint.configure(wraplength=max(300, window.winfo_width() - 30)) if e.widget is window else None, add='+')
        if self.dat:   # the quest file's object / enemy sections, one per floor; Save to Project stores them all
            bar = ttk.Frame(window, padding=(10, 0, 10, 6));bar.pack(anchor='w', fill='x')
            ttk.Label(bar, text='Section:').pack(side='left')
            self.section_labels = [row[4] for row in self.dat_rows]
            self.section_var = tk.StringVar(value=self.section_labels[[row[0] for row in self.dat_rows].index(self.section)])
            box = ttk.Combobox(bar, textvariable=self.section_var, values=self.section_labels, state='readonly', width=60)
            box.pack(side='left', padx=(6, 0))
            box.bind('<<ComboboxSelected>>', lambda _: self.section_changed())
            ttk.Label(bar, foreground='#555', text=f'Episode {"I" if self.episode == 1 else "II"} quest').pack(side='left', padx=(12, 0))
        body = ttk.Frame(window);body.pack(fill='both', expand=True, padx=10)
        body.columnconfigure(0, weight=1);body.rowconfigure(0, weight=1)
        left = ttk.Frame(body);left.grid(row=0, column=0, sticky='nsew')
        columns = ('#', 'class', 'x', 'y', 'z', 'facing', 'extra')
        self.tree = ttk.Treeview(left, columns=columns, show='headings', selectmode='browse')
        extra = 'Message label / object number' if self.kind == qs.NPC else 'WORK 1-3'
        for c, text, width in zip(columns, ('#', 'Class', 'X', 'Y', 'Z', 'Facing', extra), (40, 220, 70, 70, 70, 60, 200)):
            self.tree.heading(c, text=text);self.tree.column(c, width=width, anchor='w' if c in ('class', 'extra') else 'e')
        scroll = ttk.Scrollbar(left, orient='vertical', command=self.tree.yview);self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True);scroll.pack(side='right', fill='y')
        add_scrollbars(self.tree, vertical=scroll)
        self.tree.bind('<<TreeviewSelect>>', lambda _: self.select())
        # The form: a fixed-width, vertically scrolling column, so long field names wrap instead of running
        # past the window edge.
        side = ttk.Frame(body);side.grid(row=0, column=1, sticky='ns', padx=(10, 0))
        side.rowconfigure(0, weight=1)
        self.form_canvas = canvas = tk.Canvas(side, width=self.FORM_WIDTH, highlightthickness=0, borderwidth=0)
        form_scroll = ttk.Scrollbar(side, orient='vertical', command=canvas.yview);canvas.configure(yscrollcommand=form_scroll.set)
        canvas.grid(row=0, column=0, sticky='ns');form_scroll.grid(row=0, column=1, sticky='ns')
        self.form = ttk.Frame(canvas, padding=(4, 0))
        canvas.create_window(0, 0, window=self.form, anchor='nw', width=self.FORM_WIDTH)
        self.form.bind('<Configure>', lambda _: canvas.configure(scrollregion=canvas.bbox('all')))
        self.form.columnconfigure(1, weight=1)
        buttons = ttk.Frame(window, padding=10);buttons.pack(fill='x')
        ttk.Button(buttons, text='Duplicate', command=self.duplicate).pack(side='left')
        ttk.Button(buttons, text='Delete', command=self.delete).pack(side='left', padx=6)
        ttk.Button(buttons, text='Close', command=self.close).pack(side='right')
        ttk.Button(buttons, text='Save to Project', command=self.save).pack(side='right', padx=6)
        self.vars = {};self.current = None
        window.protocol('WM_DELETE_WINDOW', self.close)
        self.fill(select)
        if select is not None:self.window.after_idle(self.select)

    # ---- quest files (quest_dat): sections ----
    def load_section(self, index):
        """Show section `index` of the quest file (its records as edited so far in this window, else as stored)."""
        from . import quest_dat
        s = self.dat_sections[index]
        self.section = index
        self.kind = quest_dat.SECTION_KINDS[s['type']]
        self.original = s['body']
        self.records = self.section_records.get(index) or qs.parse(s['body'], self.kind)
        self.area = quest_dat.area_key(self.episode, s['floor'])
        self.choices = qs.type_choices(self.kind, self.area)

    def section_changed(self):
        labels = self.section_labels
        index = self.dat_rows[labels.index(self.section_var.get())][0]
        if index == self.section:return
        self.section_records[self.section] = self.records
        self.load_section(index)
        self.tree.heading('extra', text='Message label / object number' if self.kind == qs.NPC else 'WORK 1-3')
        self.current = None;self.fill();self.show_form(None)

    def whole(self):
        """The quest file with every section as edited in this window."""
        from . import quest_dat
        records = dict(self.section_records);records[self.section] = self.records
        sections = [dict(s, body=qs.build(records[i], quest_dat.SECTION_KINDS[s['type']])) if i in records else s
                    for i, s in enumerate(self.dat_sections)]
        return quest_dat.build(sections)

    def changed(self):
        return self.whole() != self.dat_original if self.dat else qs.build(self.records, self.kind) != self.original

    # ---- table ----
    def row(self, r):
        name = qs.friendly(qs.class_of(self.kind, self.area, r['type']), r['type'])
        if self.kind == qs.NPC:extra = f'{r["work"][4]:g} / {r["work"][3]:g}'
        else:extra = ' '.join(f'{w:#x}' for w in r['work'])
        return (r['index'], name, f'{r["pos"][0]:.1f}', f'{r["pos"][1]:.1f}', f'{r["pos"][2]:.1f}', f'{qs.facing_degrees(r):g}', extra)

    def fill(self, select=None):
        self.tree.delete(*self.tree.get_children())
        for i, r in enumerate(self.records):
            r['index'] = i;self.tree.insert('', 'end', iid=str(i), values=self.row(r))
        changed = self.changed()
        self.heading.set(f'{self.asset["name"]} — {len(self.records)} {"NPCs" if self.kind == qs.NPC else "objects"}'
                         + (' (unsaved changes)' if changed else ''))
        if select is not None and self.records:
            select = min(select, len(self.records) - 1);self.tree.selection_set(str(select));self.tree.see(str(select))
        elif not self.records:
            self.show_form(None)

    # ---- form ----
    def show_form(self, r, typed=None):
        """The form for record r. typed: {(key, sub): text} already entered (kept when the class is changed)."""
        for child in self.form.winfo_children():child.destroy()
        self.vars = {};typed = typed or {}
        if r is None:
            ttk.Label(self.form, text='Select a row.').grid(row=0, column=0, sticky='w');return
        cls = qs.class_of(self.kind, self.area, r['type'])
        rows = [('Class', 'type', None)]
        rows += [('X', 'pos', 0), ('Y', 'pos', 1), ('Z', 'pos', 2), ('Facing (degrees)', 'facing', None)]
        fields = qs.CLASS_FIELDS.get(cls or '', {})
        rows += [(fields.get('angle_x', 'Angle X'), 'angle', 0), (fields.get('angle_z', 'Angle Z'), 'angle', 2)]
        for i, label in enumerate(qs.work_labels(self.kind, cls)):rows.append((label, 'work', i))
        named_work = {int(k[4:]) - 1 for k in fields if k.startswith('work')}   # shown as signed numbers
        self.named_work = named_work
        if self.kind == qs.OBJECT:
            scale = fields.get('scale', 'Scale')
            rows += [(f'{scale} X' if 'X/Y/Z' not in scale else scale.replace('X/Y/Z', 'X'), 'scale', 0),
                     (f'{scale} Y' if 'X/Y/Z' not in scale else scale.replace('X/Y/Z', 'Y'), 'scale', 1),
                     (f'{scale} Z' if 'X/Y/Z' not in scale else scale.replace('X/Y/Z', 'Z'), 'scale', 2)]
        else:
            rows += [('TYPE (movement)', 'move', None), ('ID', 'ident', None), ('ID NUM', 'id_num', None)]
        rows += [('Block', 'block', None), ('Wave', 'wave', None)]
        line = 0
        for label, key, sub in rows:
            if key == 'type':
                # The class name list is wide: its own full-width row under the label.
                ttk.Label(self.form, text=label + ':', foreground='#555').grid(row=line, column=0, columnspan=2, sticky='w', pady=(0, 1))
                names = [f'{name} ({t:#x})' for t, name in self.choices]
                var = tk.StringVar(value=next((v for (t, _), v in zip(self.choices, names) if t == r['type']), f'Unknown type {r["type"]:#x}'))
                box = ttk.Combobox(self.form, textvariable=var, values=names, state='readonly')
                box.grid(row=line + 1, column=0, columnspan=2, sticky='ew', pady=(0, 4))
                box.bind('<<ComboboxSelected>>', lambda _: self.class_changed())   # labels, note and help follow the class
                self.vars[(key, sub)] = var;line += 2
                note = qs.class_note(cls)
                if note:   # what this class does (warps: same scene or loading, where the destination comes from)
                    ttk.Label(self.form, text=note, wraplength=self.FORM_WIDTH - 16, justify='left').grid(
                        row=line, column=0, columnspan=2, sticky='w', pady=(0, 6))
                    line += 1
                continue
            ttk.Label(self.form, text=label + ':', foreground='#555', wraplength=self.LABEL_WRAP, justify='left').grid(row=line, column=0, sticky='nw', padx=(0, 6), pady=1)
            value = qs.facing_degrees(r) if key == 'facing' else (r[key][sub] if sub is not None else r[key])
            if key == 'work' and self.kind == qs.OBJECT:value = qs.signed(value) if sub in named_work else f'{value:#x}'
            elif isinstance(value, float):value = f'{value:g}'
            if (key, sub) in typed:value = typed[(key, sub)]
            var = tk.StringVar(value=str(value))
            ttk.Entry(self.form, textvariable=var, width=16).grid(row=line, column=1, sticky='ew', pady=1)
            self.vars[(key, sub)] = var;line += 1
            names = qs.CLASS_VALUES.get(cls or '', {}).get(f'work{sub + 1}', {}) if key == 'work' else {}
            other = 'not a known value'
            if self.kind == qs.NPC and key in qs.NPC_VALUES:names, other = qs.NPC_VALUES[key]   # TYPE (movement), Wave
            if names:   # what the typed value means (Shop Generator: the counter it opens), updated while typing
                meaning = tk.StringVar()
                def show(*_, var=var, meaning=meaning, names=names, other=other):
                    try:number = qs.signed(int(var.get(), 0))
                    except ValueError:meaning.set('');return
                    meaning.set(names.get(number, other))
                var.trace_add('write', show);show()
                ttk.Label(self.form, textvariable=meaning, foreground='#2a5d8f', wraplength=self.FORM_WIDTH // 2,
                          justify='left').grid(row=line, column=1, sticky='w', pady=(0, 3))
                self.meanings = getattr(self, 'meanings', {});self.meanings[sub if key == 'work' else key] = meaning;line += 1   # not a stored field
        actions = ttk.Frame(self.form);actions.grid(row=line, column=1, sticky='w', pady=(8, 0))
        ttk.Button(actions, text='Apply', command=self.apply).pack(side='left')
        ttk.Button(actions, text='Copy', command=self.copy_settings).pack(side='left', padx=(4, 0))
        ttk.Button(actions, text='Paste', command=self.paste_settings).pack(side='left', padx=(4, 0))
        if self.kind == qs.NPC and self.show_script is not None:
            from . import quest_script
            scripts = quest_script.chapter_files(self.project.report, self.asset['name']).get('scripts', {})
            script = scripts.get('e') or next(iter(scripts.values()), None)
            if script is not None:
                label = int(r['work'][4])
                ttk.Button(self.form, text=f'Show Script (label {label})', command=lambda: self.show_script(script['id'], label)).grid(
                    row=line, column=0, sticky='w', pady=(8, 0))
        target = self.npc_entry(r)
        if target is not None:
            ttk.Button(self.form, text='Open NPC Model', command=lambda: self.open_npc(target)).grid(
                row=line + 3, column=0, sticky='w', pady=(4, 0))
        info = qs.describe(r, self.kind, self.area)
        ttk.Label(self.form, text=f'Game class: {info["class"] or "unknown"} (type {r["type"]:#x})', foreground='#555',
                  wraplength=self.FORM_WIDTH - 20, justify='left').grid(row=line + 1, column=0, columnspan=2, sticky='w', pady=(8, 0))
        # The model file the game draws for this placement, and a way to it in the Props / NPCs tab.
        model = self.model_info(r)
        self.model_label = ttk.Label(self.form, text=self.model_text(model), foreground='#555', wraplength=self.FORM_WIDTH - 20, justify='left')
        self.model_label.grid(row=line + 2, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self.prop_button = None
        if model is not None and model['tab'] == 'Props' and self.open_prop is not None:
            self.prop_button = ttk.Button(self.form, text='Show in Props Tab', command=lambda: self.open_prop(model['target']))
            self.prop_button.grid(row=line + 3, column=0, sticky='w', pady=(4, 0))
        # What the fields mean for this class (objects: Scale and WORK too), below the buttons.
        ttk.Label(self.form, text='About these fields', foreground='#555').grid(row=line + 4, column=0, columnspan=2, sticky='w', pady=(12, 2))
        for i, text in enumerate(qs.field_help(self.kind, cls)):
            ttk.Label(self.form, text=text, foreground='#555', wraplength=self.FORM_WIDTH - 20,
                      justify='left').grid(row=line + 5 + i, column=0, columnspan=2, sticky='w', pady=(0, 4))
        self.form_canvas.yview_moveto(0)

    def class_changed(self):
        """A new class picked in the list: rebuild the form for it (field names, note, help), keeping what was typed.
        Nothing is stored until Apply."""
        if self.current is None:return
        text = self.vars[('type', None)].get()
        try:new_type = int(text.rsplit('(', 1)[1].rstrip(')'), 16)
        except (IndexError, ValueError):return
        r = self.records[self.current]
        typed = {k: v.get() for k, v in self.vars.items() if k[0] != 'type'}
        if self.kind == qs.OBJECT:   # WORK: named fields as signed numbers, the others as stored (hexadecimal)
            fields = qs.CLASS_FIELDS.get(qs.class_of(self.kind, self.area, new_type) or '', {})
            named = {int(k[4:]) - 1 for k in fields if k.startswith('work')}
            for (key, sub), value in list(typed.items()):
                if key == 'work':
                    try:number = int(value, 0) & 0xFFFFFFFF
                    except ValueError:continue
                    typed[(key, sub)] = str(qs.signed(number)) if sub in named else f'{number:#x}'
        self.show_form(dict(r, type=new_type), typed)

    def model_info(self, r):
        """placement_models.Models.describe for the record: an NPC's model from its field NPC entry (the one Open NPC
        Model shows), an object's from the Props tab catalog. None when the Modkit does not know it."""
        try:
            if self.kind == qs.NPC:
                index = self.npc_entry(r, any_window=True)
                if index is None:return None
                entry = self.field_npcs[index]
                return {'tab': 'NPCs', 'target': index, 'file': entry.get('container') or entry['model_name'],
                        'models': [entry['model_name']], 'exact': True}
            if not hasattr(self, 'models'):
                from . import placement_models
                self.models = placement_models.Models(self.project.report, self.project, self.asset['name'], self.kind)
            return self.models.describe(self.area, r)
        except Exception:
            return None

    @staticmethod
    def model_text(model):
        if model is None:
            return 'Model: not known (game code draws it without a model file, or the Modkit has not worked it out)'
        names = ', '.join(model['models'])
        where = '' if model['models'] == [model['file']] else f' (in {model["file"]})'
        if not model['exact']:
            return f'Model: one or more of {names}{where}'
        return ('Models: ' if len(model['models']) > 1 else 'Model: ') + names + where

    def npc_entry(self, r, any_window=False):
        """The NPCs-tab entry this NPC record draws (npc_links), or None. any_window: also without an open_npc
        callback (the model line needs it in a window opened on its own)."""
        if self.kind != qs.NPC or (self.open_npc is None and not any_window):return None
        from . import character_catalog, npc_links
        from .catalog import resolve
        if not hasattr(self, 'field_npcs'):
            report = self.project.report
            try:self.field_npcs = character_catalog.field_npcs(report, character_catalog.GameDol(resolve(report, character_catalog.find_root(report, 'PsoV3.dol')['id'])))
            except Exception:self.field_npcs = []
        cls = qs.class_of(self.kind, self.area, r['type']);side = npc_links.side_of(self.asset['name'])
        return npc_links.entry_for(self.field_npcs, cls, side, npc_links.model_number(cls, side, r['angle'][0])) if cls else None

    def select(self):
        sel = self.tree.selection()
        self.current = int(sel[0]) if sel else None
        self.show_form(self.records[self.current] if self.current is not None else None)

    def apply(self):
        if self.current is None:return
        new = self.form_record()
        if new is None:return
        self.records[self.current] = new;self.fill(self.current)

    def copy_settings(self):
        """Copy: the form's settings below Class (typed values included) to the clipboard, exactly (qs.settings_text)."""
        if self.current is None:return
        new = self.form_record()
        if new is None:return
        text = qs.settings_text(new, self.kind)
        self.window.clipboard_clear();self.window.clipboard_append(text)

    def paste_settings(self):
        """Paste: the copied settings onto the selected placement, keeping its class (applied at once, like Apply)."""
        if self.current is None:return
        try:
            text = self.window.clipboard_get()
        except tk.TclError:
            text = ''
        try:
            new = qs.paste_settings(self.records[self.current], self.kind, text)
        except FormatError as error:
            messagebox.showerror('Paste settings', str(error), parent=self.window);return
        self.records[self.current] = new;self.fill(self.current)

    def form_record(self):
        """The selected record with the form's values (unchanged fields keep their exact stored value), or None after
        an error message."""
        r = self.records[self.current];new = dict(r, pos=list(r['pos']), angle=list(r['angle']), work=list(r['work']))
        if 'scale' in r:new['scale'] = list(r['scale'])
        try:
            for (key, sub), var in self.vars.items():
                text = var.get().strip()
                if key == 'type':
                    new['type'] = int(text.rsplit('(', 1)[1].rstrip(')'), 16) if '(' in text else r['type']
                elif key == 'facing':
                    degrees = float(text)
                    if abs((degrees - qs.facing_degrees(r) + 180) % 360 - 180) > qs.FACING_EPSILON:
                        new['angle'][1] = round(degrees * qs.ANGLE_UNITS / 360) % qs.ANGLE_UNITS
                elif key in ('pos', 'scale') or (key == 'work' and self.kind == qs.NPC):
                    value = float(text)
                    if f'{r[key][sub]:g}' != text:new[key][sub] = value
                elif key == 'work':new[key][sub] = int(text, 0) & 0xFFFFFFFF   # negative numbers: as the game stores them
                elif key == 'angle':new[key][sub] = int(text, 0)
                else:new[key] = int(text, 0)
            qs.build([new], self.kind)
        except (ValueError, IndexError, FormatError) as error:
            messagebox.showerror('Placement', f'Invalid value: {error}', parent=self.window);return None
        return new

    def duplicate(self):
        if self.current is None:return
        r = self.records[self.current];copy = dict(r, pos=[r['pos'][0] + 20, r['pos'][1], r['pos'][2]], angle=list(r['angle']), work=list(r['work']))
        if 'scale' in r:copy['scale'] = list(r['scale'])
        try:qs.build(self.records + [copy], self.kind)
        except FormatError as error:messagebox.showerror('Placement', str(error), parent=self.window);return
        self.records.append(copy);self.fill(len(self.records) - 1)

    def delete(self):
        if self.current is None:return
        del self.records[self.current];self.fill(self.current)

    def save(self):
        from .scene_import import Reader
        try:
            if self.dat:
                from . import quest_dat
                quest_dat.apply(self.project, self.asset_id, self.whole())
            else:
                qs.apply(self.project, self.asset_id, qs.build(self.records, self.kind))
        except FormatError as error:
            messagebox.showerror('Save placements', str(error), parent=self.window);return
        if self.dat:
            from . import quest_dat
            self.dat_original = Reader(self.project.report, self.project).read(self.asset_id)
            self.dat_sections = quest_dat.parse(self.dat_original);self.section_records = {}
            self.load_section(self.section)
        else:
            self.original = Reader(self.project.report, self.project).read(self.asset_id)
        self.fill(self.current);self.on_change()

    def close(self):
        if self.changed() and not messagebox.askyesno(
                'Placements', 'Close without saving the changes?', parent=self.window):
            return
        self.window.destroy()
