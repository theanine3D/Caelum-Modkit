"""Script window: a chapter/quest script's labels, what starts each one (NPC talk, calls), its instructions and
its dialogue. With a project open, a label's instructions can be edited as text and assembled (quest_script
assembler), dialogue lines edited, and the whole script exported/imported as text; Save to Project stores the
script as one Undo step."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from . import quest_script as qsc, quest_sets as sets, quest_flags as flags
from .formats import FormatError


class ScriptWindow:
    def __init__(self, root, report, project, asset_id, label=None, on_change=lambda: None, open_flags=None):
        from .scene_import import Reader
        self.report, self.project, self.asset_id, self.on_change, self.open_flags = report, project, asset_id, on_change, open_flags
        self.asset = report['assets'][asset_id]
        self.original = Reader(report, project).read(asset_id)
        self.set_script(self.original)
        self.npcs = self.load_npcs(Reader(report, project))
        self.window = window = tk.Toplevel(root)
        window.title('Script: ' + self.asset['name'])
        from . import uistate
        uistate.center(window, 1240, 800, (900, 560));window.minsize(900, 560)
        self.heading = tk.StringVar()
        ttk.Label(window, textvariable=self.heading, padding=(10, 8, 10, 2)).pack(anchor='w', fill='x')
        hint = ttk.Label(window, foreground='#555', padding=(10, 0, 10, 6), justify='left', text=(
            'Labels are the script\'s entry points: an NPC runs its Message label when talked to; other labels are called by '
            'the script, triggers or objects. Select a label to read it. ' + (
                'Edit its instructions in the text box (one per line; arg_push lines feed the instruction after them) and press '
                'Assemble Label, or edit a dialogue line below. Save to Project stores the script as one Undo step.'
                if project else 'Open a project to edit.')))
        hint.pack(anchor='w', fill='x')
        window.bind('<Configure>', lambda e: hint.configure(wraplength=max(300, window.winfo_width() - 30)) if e.widget is window else None, add='+')
        body = ttk.Panedwindow(window, orient='horizontal');body.pack(fill='both', expand=True, padx=10)
        left = ttk.Frame(body);body.add(left, weight=2)
        self.labels = ttk.Treeview(left, columns=('label', 'who', 'what'), show='headings', selectmode='browse')
        for c, text, width in (('label', 'Label', 60), ('who', 'Started by', 170), ('what', 'Content', 260)):
            self.labels.heading(c, text=text);self.labels.column(c, width=width, anchor='e' if c == 'label' else 'w', stretch=c == 'what')
        scroll = ttk.Scrollbar(left, orient='vertical', command=self.labels.yview);self.labels.configure(yscrollcommand=scroll.set)
        self.labels.pack(side='left', fill='both', expand=True);scroll.pack(side='right', fill='y')
        add_scrollbars(self.labels, vertical=scroll)
        self.labels.bind('<<TreeviewSelect>>', lambda _: self.select())
        right = ttk.Frame(body);body.add(right, weight=3)
        right.columnconfigure(0, weight=1);right.rowconfigure(1, weight=3);right.rowconfigure(4, weight=2)
        self.info = ttk.Label(right, text='', justify='left', anchor='w');self.info.grid(row=0, column=0, sticky='ew')
        right.bind('<Configure>', lambda e: self.info.configure(wraplength=max(200, e.width - 10)))
        listing = ttk.Frame(right);listing.grid(row=1, column=0, sticky='nsew', pady=(4, 2));listing.columnconfigure(0, weight=1);listing.rowconfigure(0, weight=1)
        self.text = tk.Text(listing, wrap='none', height=14, font=('Courier New', 9), undo=True);self.text.grid(row=0, column=0, sticky='nsew')
        ys = ttk.Scrollbar(listing, orient='vertical', command=self.text.yview);ys.grid(row=0, column=1, sticky='ns')
        xs = ttk.Scrollbar(listing, orient='horizontal', command=self.text.xview);xs.grid(row=1, column=0, sticky='ew')
        self.text.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.text.tag_configure('msg', foreground='#1a4fa0');self.text.tag_configure('label', foreground='#7a3e00')
        self.text.bind('<<Modified>>', lambda _: self.block_modified())
        tools = ttk.Frame(right);tools.grid(row=2, column=0, sticky='ew')
        self.assemble_button = ttk.Button(tools, text='Assemble Label', command=self.assemble);self.assemble_button.pack(side='left')
        self.revert_button = ttk.Button(tools, text='Revert Label', command=self.select);self.revert_button.pack(side='left', padx=6)
        self.block_note = ttk.Label(tools, text='', foreground='#555');self.block_note.pack(side='left', padx=6)
        ttk.Label(right, text='Dialogue of this label', foreground='#555').grid(row=3, column=0, sticky='w', pady=(6, 0))
        lines = ttk.Frame(right);lines.grid(row=4, column=0, sticky='nsew');lines.columnconfigure(0, weight=1);lines.rowconfigure(0, weight=1)
        self.lines = ttk.Treeview(lines, columns=('speaker', 'text'), show='headings', selectmode='browse', height=5)
        self.lines.heading('speaker', text='Speaker');self.lines.heading('text', text='Text')
        self.lines.column('speaker', width=170, stretch=False);self.lines.column('text', width=400)
        self.lines.grid(row=0, column=0, sticky='nsew');self.lines.bind('<<TreeviewSelect>>', lambda _: self.select_line())
        add_scrollbars(self.lines)
        editor = ttk.Frame(right);editor.grid(row=5, column=0, sticky='ew', pady=(4, 0));editor.columnconfigure(0, weight=1)
        self.line_text = tk.Text(editor, height=4, wrap='word', font=('TkDefaultFont', 10));self.line_text.grid(row=0, column=0, sticky='ew')
        self.apply_button = ttk.Button(editor, text='Apply Line', command=self.apply_line);self.apply_button.grid(row=0, column=1, sticky='n', padx=(6, 0))
        self.line_note = ttk.Label(editor, text='', foreground='#555');self.line_note.grid(row=1, column=0, columnspan=2, sticky='w')
        editor.bind('<Configure>', lambda e: self.line_note.configure(wraplength=max(200, e.width - 10)))
        buttons = ttk.Frame(window, padding=10);buttons.pack(fill='x')
        ttk.Button(buttons, text='Export Script Text…', command=self.export_text).pack(side='left')
        self.import_button = ttk.Button(buttons, text='Import Script Text…', command=self.import_text);self.import_button.pack(side='left', padx=6)
        if open_flags is not None:ttk.Button(buttons, text='Flags…', command=self.show_flags).pack(side='left', padx=6)
        ttk.Button(buttons, text='Close', command=self.close).pack(side='right')
        self.save_button = ttk.Button(buttons, text='Save to Project', command=self.save);self.save_button.pack(side='right', padx=6)
        if project is None:
            for w in (self.apply_button, self.save_button, self.assemble_button, self.revert_button, self.import_button):w.state(['disabled'])
            self.line_text.configure(state='disabled')
        window.protocol('WM_DELETE_WINDOW', self.close)
        self.current = self.current_line = None
        self.fill_labels(label)

    # ---- state: the current script bytes plus not yet applied dialogue edits ----
    def set_script(self, data):
        from .game_profiles import game
        self.script = qsc.Script(data, self.asset['name'], game(self.report));self.dialogue = self.script.dialogue();self.edits = {}

    def current_bytes(self):
        return self.script.rebuild(self.edits) if self.edits else self.script.data

    def commit_dialogue(self):
        """Fold pending dialogue edits into the script (before an instruction edit)."""
        if self.edits:self.set_script(self.script.rebuild(self.edits))

    def changed(self):
        return self.current_bytes() != self.original

    # ---- context ----
    def load_npcs(self, reader):
        """{message label: [NPC text]} and {object number: NPC text} from the chapter's NPC set."""
        files = qsc.chapter_files(self.report, self.asset['name']);self.talk, self.speakers = {}, {}
        if 'npcs' not in files:return files
        data = reader.read(files['npcs']['id']);records = sets.parse(data, sets.NPC)
        area = sets.area_of(files['npcs']['name'], sets.NPC, {r['type'] for r in records})
        for r in records:
            name = f'#{r["index"]} ' + sets.friendly(sets.class_of(sets.NPC, area, r['type']), r['type'])
            self.talk.setdefault(int(r['work'][4]), []).append(name)
            self.speakers.setdefault(int(r['work'][3]), name)
        return files

    def speaker(self, value):
        if value is None:return '(continues)'
        if value < 100:return f'speaker {value} (not a field NPC)'
        return self.speakers.get(value, f'object {value} (not in this chapter\'s NPC set)')

    # ---- labels ----
    def fill_labels(self, select=None):
        self.labels.delete(*self.labels.get_children())
        callers = self.script.jumps_to();lines = self.texts()
        for label in self.script.used_labels():
            who = ', '.join(self.talk.get(label, []))
            if not who and label in callers:who = 'called by label ' + ', '.join(str(c) for c in sorted({c for c in callers[label] if c is not None})[:4])
            what = next((d['text'] for d in lines if d['label'] == label), None)
            what = what.replace('\n', ' ')[:80] if what else self.script.summary(label, self.dialogue)
            self.labels.insert('', 'end', iid=str(label), values=(label, who or ('script start' if label == 0 else ''), what))
        self.heading.set(f'{self.asset["name"]} — {qsc.LANGUAGES.get(qsc.language(self.asset["name"]), "")} · {len(self.script.used_labels())} labels · '
                         f'{len(self.dialogue):,} text strings' + (' · unsaved changes' if self.changed() else ''))
        if select is not None and self.labels.exists(str(select)):
            self.labels.selection_set(str(select));self.labels.see(str(select))

    def texts(self):
        return [dict(d, text=self.edits.get(d['string'], d['text'])) for d in self.dialogue]

    def select(self):
        sel = self.labels.selection()
        if not sel:return
        self.current = label = int(sel[0])
        notes = []
        if label in self.talk:notes.append('Runs when talking to ' + ', '.join(self.talk[label]) + ' (their Message label).')
        callers = sorted({c for c in self.script.jumps_to().get(label, []) if c is not None})
        if callers:notes.append('Jumped to / called from label ' + ', '.join(map(str, callers[:12])) + ('…' if len(callers) > 12 else '') + '.')
        self.info.configure(text=f'Label {label}. ' + ' '.join(notes))
        start, end, items = qsc.label_block(self.script, label)
        view = qsc.Script(self.current_bytes(), self.asset['name'], self.script.game) if self.edits else self.script
        if self.edits:start, end, items = qsc.label_block(view, label)
        self.text.configure(state='normal');self.text.delete('1.0', 'end')
        for line in flags.annotate(qsc.to_text(view, items[start:end]), self.project).splitlines():
            stripped = line.strip()
            tag = 'label' if stripped.startswith('label ') else ('msg' if stripped.split(' ', 1)[0] in qsc.MESSAGE_OPS or stripped.startswith('arg_pushs') else ())
            self.text.insert('end', line + '\n', tag)
        self.text.edit_reset();self.text.edit_modified(False);self.block_note.configure(text='')
        if self.project is None:self.text.configure(state='disabled')
        self.lines.delete(*self.lines.get_children())
        for d in self.texts():
            if d['label'] == label:
                who = self.speaker(d['speaker']) if d['op'] == 'message' else ('(continues)' if d['op'] == 'add_msg' else d['op'])
                self.lines.insert('', 'end', iid=str(d['string']), values=(who, d['text'].replace('\n', ' ⏎ ')))
        self.current_line = None;self.set_line_text('')

    # ---- instruction editing ----
    def block_modified(self):
        if self.text.edit_modified():self.block_note.configure(text='Edited — press Assemble Label to apply.')

    def assemble(self):
        if self.current is None or self.project is None:return
        text = self.text.get('1.0', 'end-1c')
        try:
            self.commit_dialogue()
            data = qsc.replace_block(self.script, self.current, text)
            qsc.validate(data, self.asset['name'])
        except FormatError as error:
            messagebox.showerror('Assemble', str(error), parent=self.window);return
        self.set_script(data);label = self.current
        self.fill_labels(label);self.select()
        self.block_note.configure(text='Assembled.')

    def export_text(self):
        stem = self.asset['name'].rsplit('/', 1)[-1].rsplit('.', 1)[0]
        path = filedialog.asksaveasfilename(parent=self.window, title='Export script text', defaultextension='.txt',
                                            initialfile=stem + '.txt', filetypes=[('Script text', '*.txt')])
        if not path:return
        script = qsc.Script(self.current_bytes(), self.asset['name'], self.script.game)
        header = (f'# {self.asset["name"]} — Caelum Modkit script text. One instruction per line; "label N:" marks a label;\n'
                  '# arg_push lines feed the instruction after them; "#" starts a comment. Import with Import Script Text….\n\n')
        Path(path).write_text(header + flags.annotate(qsc.to_text(script), self.project), encoding='utf-8')

    def import_text(self):
        if self.project is None:return
        path = filedialog.askopenfilename(parent=self.window, title='Import script text', filetypes=[('Script text', '*.txt')])
        if not path:return
        try:
            text = Path(path).read_text(encoding='utf-8')
            data = qsc.assemble(self.script, qsc.parse_text(text, self.asset['name']))
            qsc.validate(data, self.asset['name'])
        except (OSError, UnicodeDecodeError, FormatError) as error:
            messagebox.showerror('Import script text', str(error), parent=self.window);return
        self.set_script(data);self.fill_labels(self.current)
        if self.current is not None and self.labels.exists(str(self.current)):self.select()

    def show_flags(self):
        """Open the Flags window on the first flag of the selected label (if any)."""
        first = None
        if self.current is not None:
            start, end, items = qsc.label_block(self.script, self.current)
            first = next((i.args[0][1] for i in items[start:end] if not isinstance(i, tuple) and i.name in flags.FLAG_OPS), None)
        self.open_flags(first)

    # ---- dialogue editing ----
    def set_line_text(self, text):
        state = self.line_text.cget('state');self.line_text.configure(state='normal')
        self.line_text.delete('1.0', 'end');self.line_text.insert('1.0', text);self.line_text.configure(state=state)

    def select_line(self):
        sel = self.lines.selection()
        if not sel:return
        self.current_line = number = int(sel[0])
        self.set_line_text(self.edits.get(number, self.dialogue[number]['text']))
        longest = max((len(l) for d in self.dialogue for l in d['text'].split('\n')), default=0)
        self.line_note.configure(text=f'Line breaks are kept as typed. Markup such as <color 4>…<color 0> and <name hero> stays as text. '
                                      f'The longest stock line in this script is {longest} characters.')

    def apply_line(self):
        if self.current_line is None or self.project is None:return
        text = self.line_text.get('1.0', 'end-1c')
        try:self.script.rebuild({self.current_line: text})
        except FormatError as error:
            messagebox.showerror('Dialogue', str(error), parent=self.window);return
        if text == self.dialogue[self.current_line]['text']:self.edits.pop(self.current_line, None)
        else:self.edits[self.current_line] = text
        label, line = self.current, self.current_line
        self.fill_labels(label);self.select()
        if self.lines.exists(str(line)):self.lines.selection_set(str(line))

    def save(self):
        if self.project is None:return
        try:
            data = self.current_bytes()
            qsc.apply(self.project, self.asset_id, data)
        except FormatError as error:
            messagebox.showerror('Save script', str(error), parent=self.window);return
        from .scene_import import Reader
        self.original = Reader(self.report, self.project).read(self.asset_id)
        self.set_script(self.original);label = self.current;self.fill_labels(label);self.on_change()

    def close(self):
        if (self.changed() or self.text.edit_modified()) and self.project is not None and not messagebox.askyesno(
                'Script', 'Close without saving the script changes?', parent=self.window):
            return
        self.window.destroy()
