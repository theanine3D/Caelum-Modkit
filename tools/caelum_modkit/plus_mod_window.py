"""File > Convert Plus Mod…: turns the Episode III Plus files (a folder with PsoV3.dol, the card table, card text and
card pictures) into project edits (plus_mod.py). Check reads the folder and lists what will change; Convert writes it
as one Undo step. Disk work runs off the Tk thread on a private copy of the project, published on Tk's thread."""
import copy
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from . import plus_mod, i18n

TITLE = 'Convert Plus Mod'


class PlusModWindow:
    def __init__(self, root, project, on_done=None):
        self.project, self.on_done = project, on_done
        self.events = queue.Queue();self.busy = False;self.plan = None
        self.window = w = tk.Toplevel(root)
        w.title(TITLE);w.transient(root);w.resizable(False, False)
        w.protocol('WM_DELETE_WINDOW', self.close)
        body = ttk.Frame(w, padding=16);body.pack(fill='both', expand=True)
        ttk.Label(body, wraplength=600, justify='left',
                  text='Choose the folder of the Episode III Plus mod files: the folder that holds PsoV3.dol, '
                       'or the folder with its "root" folder inside.').pack(fill='x')
        row = ttk.Frame(body);row.pack(fill='x', pady=(8, 8))
        self.path = tk.StringVar()
        self.path_entry = ttk.Entry(row, textvariable=self.path, width=72);self.path_entry.pack(side='left', fill='x', expand=True)
        self.browse_button = ttk.Button(row, text='Browse…', command=self.browse);self.browse_button.pack(side='left', padx=(8, 0))
        for text in (
                'Plus replaces this project\'s own changes to the card table, the card text, the card pictures it '
                'changes and the COM decks.',
                'The new game rules (card pack sizes, the cards of a new save, the deck editor\'s card order, the '
                'turned-off deck check and the extra sound chat sounds) work in Caelum only. Online they apply only '
                'when the server provides the pack.'):
            ttk.Label(body, wraplength=600, justify='left', text=text).pack(fill='x', pady=(4, 4))
        self.summary = tk.Text(body, width=80, height=12, wrap='word', state='disabled')
        self.summary.pack(fill='both', pady=(6, 6))
        self.status = tk.StringVar(value='Press Check to see what will change. Nothing changes before you press Convert.')
        ttk.Label(body, textvariable=self.status, wraplength=600, justify='left').pack(anchor='w')
        self.bar = ttk.Progressbar(body, mode='indeterminate');self.bar.pack(fill='x', pady=8)
        buttons = ttk.Frame(body);buttons.pack(anchor='e')
        self.check_button = ttk.Button(buttons, text='Check', command=self.check);self.check_button.pack(side='left', padx=(0, 8))
        self.convert_button = ttk.Button(buttons, text='Convert', command=self.convert);self.convert_button.pack(side='left', padx=(0, 8))
        self.convert_button.state(['disabled'])
        self.close_button = ttk.Button(buttons, text='Close', command=self.close);self.close_button.pack(side='left')
        self.controls = [self.path_entry, self.browse_button, self.check_button]
        self.path.trace_add('write', lambda *_: self.forget())
        w.grab_set()

    def show(self, lines):
        self.summary.configure(state='normal');self.summary.delete('1.0', 'end')
        self.summary.insert('end', '\n'.join(i18n.tr(line) for line in lines));self.summary.configure(state='disabled')

    def forget(self):
        if not self.busy:
            self.plan = None;self.convert_button.state(['disabled'])

    def browse(self):
        path = filedialog.askdirectory(parent=self.window, title='Choose the Episode III Plus folder', mustexist=True)
        if path:
            self.path.set(path)

    def run(self, job, worker, before, name):
        self.busy = True
        for control in self.controls + [self.convert_button, self.close_button]:
            control.state(['disabled'])
        self.bar.start()
        def work():
            try:
                self.events.put(('done', (job(worker), before, worker)))
            except Exception as error:
                self.events.put(('error', str(error)))
        threading.Thread(target=work, name=name, daemon=True).start()
        self.window.after(50, self.poll)

    def worker(self):
        before = copy.deepcopy(self.project.state)
        worker = copy.copy(self.project)
        worker.state = copy.deepcopy(before);worker.report = copy.deepcopy(self.project.report)
        return worker, before

    def check(self):
        if self.busy:return
        path = self.path.get().strip()
        if not path:
            messagebox.showinfo(TITLE, 'Choose the Episode III Plus folder first.', parent=self.window);return
        self.mode = 'check';self.show([])
        worker, before = self.worker()
        progress = lambda m: self.events.put(('progress', m))
        self.run(lambda p: plus_mod.analyse(p, path, progress), worker, before, 'caelum-plus-check')

    def convert(self):
        if self.busy or self.plan is None:return
        if not messagebox.askyesno(TITLE, 'Convert the Plus mod into this project? It replaces the project\'s own '
                                          'changes to the card table, card text, those card pictures and the COM decks. '
                                          'Undo takes the whole conversion back.', parent=self.window):
            return
        self.mode = 'convert';plan = self.plan
        worker, before = self.worker()
        progress = lambda m: self.events.put(('progress', m))
        self.run(lambda p: plus_mod.apply(p, plan, progress), worker, before, 'caelum-plus-convert')

    def plan_lines(self, plan):
        lines = ['The card table and the card text are replaced with the Plus versions.']
        if plan['tidied_text']:
            lines.append('Empty last text pages are removed from cards ' + ', '.join(str(c) for c in plan['tidied_text']) + '.')
        lines.append(f"{len(plan['members'])} card pictures change.")
        lines.append(f"{len(plan['decks'])} COM decks change.")
        from . import game_rules
        return lines + game_rules.summary(plan['rules'])

    def poll(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            if kind == 'progress':
                self.status.set(value);continue
            self.busy = False;self.bar.stop()
            for control in self.controls + [self.close_button]:
                control.state(['!disabled'])
            if kind == 'error':
                self.plan = None
                self.status.set('Nothing was changed.');messagebox.showerror(TITLE, value, parent=self.window)
                return
            value, before, worker = value
            if self.mode == 'check':
                self.plan = value;self.show(self.plan_lines(value))
                self.convert_button.state(['!disabled'])
                self.status.set('Press Convert to write these changes into the project.')
                return
            if self.project.state != before:
                self.status.set('The project changed while converting. Please try again.');return
            self.project.state = worker.state;self.project.report = worker.report
            self.plan = None
            if self.on_done:self.on_done(value)
            message = i18n.tr(f"Converted: {value['decks']} COM decks and {value['art']} card pictures. "
                              'Undo takes it all back. Save the project, then build the modpack.')
            if value['skipped_decks']:
                message += '\n' + i18n.tr('COM decks left out because of problems: ' +
                                          ', '.join(str(n) for n in value['skipped_decks']))
            self.status.set(message)
            return
        if self.busy:self.window.after(50, self.poll)

    def close(self):
        if not self.busy:self.window.destroy()
