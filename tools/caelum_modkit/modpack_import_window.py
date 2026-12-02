"""Modal ZIP import window; disk work runs off the Tk thread."""
import queue
import copy
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from . import modpack_import


class ImportWindow:
    def __init__(self, root, project, on_done=None):
        self.project, self.on_done = project, on_done
        self.events = queue.Queue();self.busy = False
        self.window = w = tk.Toplevel(root)
        w.title('Import from Modpack');w.transient(root);w.resizable(False, False)
        w.protocol('WM_DELETE_WINDOW', self.close)
        body = ttk.Frame(w, padding=16);body.pack(fill='both', expand=True)
        ttk.Label(body, text='Select a regular, unencrypted Caelum modpack ZIP.').pack(anchor='w')
        row = ttk.Frame(body);row.pack(fill='x', pady=(8, 12))
        self.path = tk.StringVar()
        self.path_entry = ttk.Entry(row, textvariable=self.path, width=64);self.path_entry.pack(side='left', fill='x', expand=True)
        self.browse_button = ttk.Button(row, text='Browse…', command=self.browse);self.browse_button.pack(side='left', padx=(8, 0))
        ttk.Label(body, text='Import content into these tabs:').pack(anchor='w')
        checks = ttk.Frame(body);checks.pack(fill='x', pady=6)
        self.tabs = {};self.controls = [self.path_entry, self.browse_button]
        for n, name in enumerate(modpack_import.CATEGORIES):
            var = tk.BooleanVar(value=True);self.tabs[name] = var
            b = ttk.Checkbutton(checks, text=name, variable=var)
            b.grid(row=n // 4, column=n % 4, sticky='w', padx=(0, 24), pady=3);self.controls.append(b)
        row = ttk.Frame(body);row.pack(anchor='w', pady=(0, 10))
        for label, value in (('Select All', True), ('Select None', False)):
            b = ttk.Button(row, text=label, command=lambda v=value: self.select(v));b.pack(side='left', padx=(0, 8));self.controls.append(b)
        self.overwrite = tk.BooleanVar(value=False)
        self.merge = tk.BooleanVar(value=True)
        for label, var in (('Allow Overwrites', self.overwrite), ('Merge Custom Card Data', self.merge)):
            b = ttk.Checkbutton(body, text=label, variable=var);b.pack(anchor='w', pady=3);self.controls.append(b)
        for text in (
                'Allow Overwrites replaces files that this project already changes. Leave it off to keep those files.',
                'Merge Custom Card Data keeps existing card changes and moves incoming custom cards to unused numbers when needed. If there are not enough free card slots, nothing is imported.',
                'Some tabs share a game file. Selecting either tab imports that whole file.',
                'Moved card numbers are listed after import. Update any quests or decks that refer to those cards.'):
            ttk.Label(body, wraplength=550, justify='left', text=text).pack(fill='x', pady=(5, 4))
        self.status = tk.StringVar(value='The import can be undone with Undo.')
        ttk.Label(body, textvariable=self.status, wraplength=550).pack(anchor='w')
        self.bar = ttk.Progressbar(body, mode='indeterminate');self.bar.pack(fill='x', pady=8)
        buttons = ttk.Frame(body);buttons.pack(anchor='e')
        self.import_button = ttk.Button(buttons, text='Import', command=self.start);self.import_button.pack(side='left', padx=(0, 8));self.controls.append(self.import_button)
        self.close_button = ttk.Button(buttons, text='Close', command=self.close);self.close_button.pack(side='left')
        w.grab_set()

    def select(self, value):
        for var in self.tabs.values():var.set(value)

    def browse(self):
        path = filedialog.askopenfilename(parent=self.window, title='Choose Modpack ZIP', filetypes=[('Modpack ZIP', '*.zip')])
        if path:
            # Reject sealed packs immediately on selection, as well as on Import.
            try:
                import zipfile
                with zipfile.ZipFile(path) as z:
                    if any(i.filename.lower().rsplit('/', 1)[-1] in ('caelum_server_pack.txt', 'caelum_server_pack.idx') or i.flag_bits & 0x2041 for i in z.infolist()):
                        raise ValueError('Encrypted server modpacks cannot be imported. Select a regular, unencrypted modpack ZIP instead.')
                self.path.set(path)
            except Exception as error:
                self.path.set('');messagebox.showerror('Import from Modpack', str(error), parent=self.window)

    def start(self):
        if self.busy:return
        path = self.path.get().strip();tabs = [k for k, v in self.tabs.items() if v.get()]
        if not path or not tabs:
            messagebox.showinfo('Import from Modpack', 'Choose a modpack ZIP and select at least one tab.', parent=self.window);return
        self.busy = True
        for control in self.controls:control.state(['disabled'])
        self.close_button.state(['disabled']);self.bar.start()
        overwrite, merge = self.overwrite.get(), self.merge.get()
        # Work against a private state/catalog. The main window can keep polling
        # without seeing a half-imported project; publish only on Tk's thread.
        before = copy.deepcopy(self.project.state)
        worker = copy.copy(self.project)
        worker.state = copy.deepcopy(before);worker.report = copy.deepcopy(self.project.report)
        def work():
            try:
                result = modpack_import.import_pack(worker, path, tabs, overwrite=overwrite, merge_cards=merge,
                                                   progress=lambda m: self.events.put(('progress', m)))
                self.events.put(('done', (result, before, worker)))
            except Exception as error:self.events.put(('error', str(error)))
        threading.Thread(target=work, name='caelum-import-pack', daemon=True).start()
        self.window.after(50, self.poll)

    def poll(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            if kind == 'progress':self.status.set(value);continue
            self.busy = False;self.bar.stop()
            for control in self.controls:control.state(['!disabled'])
            self.close_button.state(['!disabled'])
            if kind == 'error':
                self.status.set('Nothing was imported.');messagebox.showerror('Import from Modpack', value, parent=self.window)
            else:
                value, before, worker = value
                if self.project.state != before:
                    self.status.set('The project changed while importing. Please try again.');return
                self.project.state = worker.state;self.project.report = worker.report
                if self.on_done:self.on_done(value)
                self.status.set(f"Imported {value['files']} files and {len(value['cards'])} custom cards. Kept {value['skipped']} existing files. Save the project before building.")
                moved = ', '.join(f'{old} → {new}' for old, new in value['cards'].items() if old != new)
                if moved:self.status.set(self.status.get() + '\n' + f'Moved card numbers: {moved}')
            return
        if self.busy:self.window.after(50, self.poll)

    def close(self):
        if not self.busy:self.window.destroy()
