"""Flags window: every story flag with its meaning from the game code, where scripts set/clear/test it, and the
project's own names for flags (saved with the project)."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import quest_flags as qf
from .formats import FormatError


class FlagsWindow:
    def __init__(self, root, report, project, open_script=None, on_change=lambda: None, select=None):
        from .scene_import import Reader
        self.report, self.project, self.open_script, self.on_change = report, project, open_script, on_change
        self.usage = qf.usage(report, Reader(report, project))
        self.window = window = tk.Toplevel(root)
        window.title('Story flags')
        from . import uistate
        uistate.center(window, 1150, 720, (860, 480));window.minsize(860, 480)
        hint = ttk.Label(window, foreground='#555', padding=(10, 8, 10, 6), justify='left', text=(
            'The game keeps 8,192 story flags. Names in brackets come from the game code; the rest are grouped by the range '
            'the game resets them with. Select a flag to see where the English chapter scripts set, clear or test it '
            '(double-click a row to open that label). ' + ('Give a flag your own name below; it is saved with the project '
                                                           'and shown in the Script window.' if project else 'Open a project to name flags.')))
        hint.pack(anchor='w', fill='x')
        window.bind('<Configure>', lambda e: hint.configure(wraplength=max(300, window.winfo_width() - 30)) if e.widget is window else None, add='+')
        bar = ttk.Frame(window, padding=(10, 0, 10, 6));bar.pack(fill='x')
        ttk.Label(bar, text='Find:').pack(side='left')
        self.search = tk.StringVar();self.search.trace_add('write', lambda *_: self.fill())
        ttk.Entry(bar, textvariable=self.search, width=30).pack(side='left', padx=6)
        self.used_only = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='Only flags the scripts use', variable=self.used_only, command=self.fill).pack(side='left', padx=12)
        self.count = ttk.Label(bar, text='', foreground='#555');self.count.pack(side='right')
        body = ttk.Panedwindow(window, orient='horizontal');body.pack(fill='both', expand=True, padx=10)
        left = ttk.Frame(body);body.add(left, weight=3)
        self.tree = ttk.Treeview(left, columns=('flag', 'name', 'uses'), show='headings', selectmode='browse')
        for c, text, width in (('flag', 'Flag', 60), ('name', 'Name', 330), ('uses', 'Used in', 240)):
            self.tree.heading(c, text=text);self.tree.column(c, width=width, anchor='e' if c == 'flag' else 'w', stretch=c != 'flag')
        scroll = ttk.Scrollbar(left, orient='vertical', command=self.tree.yview);self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True);scroll.pack(side='right', fill='y')
        add_scrollbars(self.tree, vertical=scroll)
        self.tree.bind('<<TreeviewSelect>>', lambda _: self.select())
        right = ttk.Frame(body, padding=(10, 0));body.add(right, weight=2)
        right.columnconfigure(0, weight=1);right.rowconfigure(3, weight=1)
        self.title = ttk.Label(right, text='', font=('TkDefaultFont', 11, 'bold'));self.title.grid(row=0, column=0, sticky='w')
        self.meaning = ttk.Label(right, text='', justify='left', wraplength=380);self.meaning.grid(row=1, column=0, sticky='ew', pady=(4, 8))
        right.bind('<Configure>', lambda e: self.meaning.configure(wraplength=max(200, e.width - 20)))
        name_row = ttk.Frame(right);name_row.grid(row=2, column=0, sticky='ew', pady=(0, 8));name_row.columnconfigure(1, weight=1)
        ttk.Label(name_row, text='Your name:').grid(row=0, column=0, sticky='w')
        self.name = tk.StringVar();self.name_entry = ttk.Entry(name_row, textvariable=self.name);self.name_entry.grid(row=0, column=1, sticky='ew', padx=6)
        self.name_button = ttk.Button(name_row, text='Set Name', command=self.set_name);self.name_button.grid(row=0, column=2)
        if project is None:
            self.name_entry.state(['disabled']);self.name_button.state(['disabled'])
        self.uses = ttk.Treeview(right, columns=('where', 'label', 'what'), show='headings', selectmode='browse', height=8)
        for c, text, width in (('where', 'Script', 170), ('label', 'Label', 60), ('what', 'Does', 80)):
            self.uses.heading(c, text=text);self.uses.column(c, width=width, anchor='w')
        self.uses.grid(row=3, column=0, sticky='nsew');self.uses.bind('<Double-1>', lambda _: self.open_use())
        add_scrollbars(self.uses)
        buttons = ttk.Frame(window, padding=10);buttons.pack(fill='x')
        ttk.Button(buttons, text='Close', command=window.destroy).pack(side='right')
        self.current = None;self.use_targets = []
        self.fill()
        if select is not None and self.tree.exists(str(select)):
            self.tree.selection_set(str(select));self.tree.see(str(select));self.select()

    def summary(self, n):
        uses = self.usage.get(n, [])
        chapters = []
        for asset_id, _, _ in uses:
            name = qf.chapter_name(self.report['assets'][asset_id]['name'])
            if name not in chapters:chapters.append(name)
        return ', '.join(chapters[:4]) + (f' (+{len(chapters) - 4})' if len(chapters) > 4 else '')

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        text = self.search.get().strip().lower();own = qf.names(self.project);shown = 0
        flags = sorted(self.usage) if self.used_only.get() else range(qf.COUNT)
        for n in flags:
            name = own.get(n) or qf.engine(n)[0]
            row = (n, name + (f'  [{qf.engine(n)[0]}]' if n in own else ''), self.summary(n))
            if text and text not in ' '.join(map(str, row)).lower():continue
            self.tree.insert('', 'end', iid=str(n), values=row);shown += 1
        self.count.configure(text=f'{shown:,} shown · {len(self.usage):,} used by scripts · {len(own)} named in this project')

    def select(self):
        sel = self.tree.selection()
        if not sel:return
        self.current = n = int(sel[0]);name, meaning = qf.engine(n)
        word, mask = 0x804A6A10 + n // 32 * 4, 0x80000000 >> (n % 32)
        self.title.configure(text=f'Flag {n} — {qf.label(n, self.project)}')
        self.meaning.configure(text=f'{meaning}\nStored at 0x{word:08X}, bit 0x{mask:08X}.')
        self.name.set(qf.names(self.project).get(n, ''))
        self.uses.delete(*self.uses.get_children());self.use_targets = []
        for k, (asset_id, label, action) in enumerate(self.usage.get(n, [])):
            self.uses.insert('', 'end', iid=str(k), values=(qf.chapter_name(self.report['assets'][asset_id]['name']), label, action))
            self.use_targets.append((asset_id, label))

    def open_use(self):
        sel = self.uses.selection()
        if sel and self.open_script:self.open_script(*self.use_targets[int(sel[0])])

    def set_name(self):
        if self.project is None or self.current is None:return
        try:qf.set_name(self.project, self.current, self.name.get())
        except FormatError as error:
            messagebox.showerror('Flag name', str(error), parent=self.window);return
        n = self.current;self.fill()
        if self.tree.exists(str(n)):self.tree.selection_set(str(n));self.tree.see(str(n));self.select()
        self.on_change()
