"""Story Character Weapons window (Cards tab tool): the weapon each Story Character holds from the start of a battle.
Pick a Story Character, then a weapon item card (its weapon) or No Weapon; Restore gives back the game's own. For an
Arkz character, "Show the real materials" turns off the hologram look its items get in battle. Each change is stored
in caelum_sc_weapons.txt (sc_weapons.py) as one Undo step."""

import tkinter as tk
from tkinter import ttk, messagebox

from . import sc_weapons as sw
from .formats import FormatError
from .scroll_frame import add_scrollbars

INTRO = ('The weapon each Story Character holds from the start of a battle. In the original game the Arkz characters '
         'hold the weapon of one item card each (Endu: Flowen\'s Sword) and the Hunters characters hold nothing until '
         'an item card is played. Give a character the weapon of any weapon item card, or none. The weapon also picks '
         'the character\'s stance and attack moves; the battle rules do not change. In battle the game draws an Arkz '
         'character\'s items with a hologram look; "Show the real materials" draws them with their own textures. '
         'Caelum reads this from the modpack (caelum_sc_weapons.txt). In online mode, only from a modpack the server '
         'provides.')


class ScWeaponWindow:
    def __init__(self, root, report, project, on_done=None):
        if project is None:
            raise FormatError('Open or create a project first: the Story Character weapons are part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        from . import com_decks as cd
        self.records = cd.card_table(report, project)
        self.weapons = sw.weapons(report, project, self.records)
        self.card = None
        self.window = window = tk.Toplevel(root)
        window.title('Story Character Weapons')
        from . import uistate
        uistate.center(window, 1060, 680, (900, 560));window.minsize(900, 560)
        window.columnconfigure(0, weight=1);window.rowconfigure(1, weight=1)
        ttk.Label(window, text=INTRO, wraplength=1010, justify='left', padding=(12, 10, 12, 6)).grid(row=0, column=0, sticky='ew')
        body = ttk.Frame(window, padding=(12, 4));body.grid(row=1, column=0, sticky='nsew')
        body.columnconfigure(0, weight=3);body.columnconfigure(1, weight=2);body.rowconfigure(0, weight=1)
        left = ttk.Frame(body);left.grid(row=0, column=0, sticky='nsew', padx=(0, 10))
        left.columnconfigure(0, weight=1);left.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(left, columns=('side', 'game', 'weapon', 'look'), show='headings', selectmode='browse')
        for column, text, width in (('side', 'Side', 70), ('game', 'Game\'s weapon', 180), ('weapon', 'Weapon with this modpack', 210),
                                    ('look', 'Look in battle', 120)):
            self.tree.heading(column, text=text);self.tree.column(column, width=width, stretch=column != 'side')
        self.tree.heading('#0', text='Story Character')
        self.tree.configure(show='tree headings');self.tree.column('#0', width=190)
        bar = ttk.Scrollbar(left, orient='vertical', command=self.tree.yview);self.tree.configure(yscrollcommand=bar.set)
        self.tree.grid(row=0, column=0, sticky='nsew');bar.grid(row=0, column=1, sticky='ns')
        add_scrollbars(self.tree, vertical=bar)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.select())
        right = ttk.Frame(body);right.grid(row=0, column=1, sticky='nsew')
        right.columnconfigure(0, weight=1);right.rowconfigure(3, weight=1)
        self.selected = tk.StringVar(value='Select a Story Character.')
        self.selected_label = ttk.Label(right, textvariable=self.selected, wraplength=360, justify='left')
        self.selected_label.grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(right, text='Weapon item cards:').grid(row=1, column=0, sticky='w', pady=(8, 0))
        self.search = tk.StringVar();self.search.trace_add('write', lambda *a: self.fill_picker())
        ttk.Entry(right, textvariable=self.search).grid(row=2, column=0, columnspan=2, sticky='ew', pady=(0, 4))
        self.picker = tk.Listbox(right, height=16, exportselection=False, activestyle='none')
        pbar = ttk.Scrollbar(right, orient='vertical', command=self.picker.yview);self.picker.configure(yscrollcommand=pbar.set)
        self.picker.grid(row=3, column=0, sticky='nsew');pbar.grid(row=3, column=1, sticky='ns')
        add_scrollbars(self.picker, vertical=pbar)
        self.picker.bind('<Double-Button-1>', lambda e: self.give())
        self.picker.bind('<<ListboxSelect>>', lambda e: self.update_buttons())
        tools = ttk.Frame(right);tools.grid(row=4, column=0, columnspan=2, sticky='w', pady=(6, 0))
        self.buttons = {}
        for label, command in (('Give This Weapon', self.give), ('No Weapon', self.no_weapon), ('Restore', self.restore)):
            b = ttk.Button(tools, text=label, command=command);b.pack(side='left', padx=(0, 6))
            self.buttons[label] = b
        self.solid = tk.BooleanVar(value=False)
        self.solid_check = ttk.Checkbutton(right, text='Show the real materials (no hologram)', variable=self.solid,
                                           command=self.set_solid)
        self.solid_check.grid(row=5, column=0, columnspan=2, sticky='w', pady=(10, 0))
        self.solid_note = ttk.Label(right, foreground='#555', wraplength=360, justify='left', text=(
            'Arkz characters only: Disables the translucent, hologram-like material normally used by the game when '
            'rendering any Arkz character weapons'))
        self.solid_note.grid(row=6, column=0, columnspan=2, sticky='ew', padx=(22, 0))
        # wrap to the panel's width as the window is sized (a fixed width ran past a narrow panel and was cut off)
        right.bind('<Configure>', lambda e: (self.solid_note.configure(wraplength=max(120, e.width - 30)),
                                             self.selected_label.configure(wraplength=max(120, e.width - 8))), add='+')
        foot = ttk.Frame(window, padding=(12, 6, 12, 10));foot.grid(row=2, column=0, sticky='ew')
        self.status = tk.StringVar()
        ttk.Label(foot, textvariable=self.status, foreground='#555').pack(side='left')
        ttk.Button(foot, text='Close', command=window.destroy).pack(side='right')
        self.fill_picker()
        self.fill_tree()
        self.update_buttons()

    @staticmethod
    def weapon_text(code, name):
        if not code:
            return 'None'
        return f'{name} ({sw.describe_code(code)})' if name else f'Code {sw.describe_code(code)}'

    def fill_tree(self, select=None):
        self.tree.delete(*self.tree.get_children())
        self.rows = {r['card']: r for r in sw.characters(self.report, self.project, self.records)}
        for card, row in self.rows.items():
            weapon = self.weapon_text(row['code'], row['weapon_name'])
            if row['weapon_changed']:
                weapon += ' ✎'
            elif row['value'] is None and row['inherited'] is not None:
                weapon += ' (from its base card)'
            look = '' if row['side'] != 'Arkz' else 'Real materials ✎' if row['solid'] else 'Hologram'
            self.tree.insert('', 'end', iid=str(card), text=f"{card:03d} · {row['name']}",
                             values=(row['side'], self.weapon_text(row['stock'], row['stock_name']), weapon, look))
        if select is not None and str(select) in self.tree.get_children():
            self.tree.selection_set(str(select));self.tree.see(str(select))

    def fill_picker(self):
        text = self.search.get().strip().lower()
        self.shown = [w for w in self.weapons if not text or text in f'{w[0]:03d} {w[1]}'.lower()]
        self.picker.delete(0, 'end')
        for card, name, code in self.shown:
            self.picker.insert('end', f'{card:03d} · {name} ({sw.describe_code(code)})')
        self.update_buttons()

    def select(self):
        sel = self.tree.selection()
        self.card = int(sel[0]) if sel else None
        if self.card is None:
            self.selected.set('Select a Story Character.')
        else:
            row = self.rows[self.card]
            self.selected.set(f"{row['name']} holds: {self.weapon_text(row['code'], row['weapon_name'])}")
            current = next((i for i, w in enumerate(self.shown) if row['code'] and w[2] == row['code']), None)
            self.picker.selection_clear(0, 'end')
            if current is not None:
                self.picker.selection_set(current);self.picker.see(current)
        self.update_buttons()

    def update_buttons(self):
        has = self.card is not None
        row = self.rows.get(self.card) if has else None
        self.buttons['Give This Weapon'].configure(state='normal' if has and self.picker.curselection() else 'disabled')
        self.buttons['No Weapon'].configure(state='normal' if has and row['code'] else 'disabled')
        self.buttons['Restore'].configure(state='normal' if has and row['weapon_changed'] else 'disabled')
        arkz = has and row['side'] == 'Arkz'
        self.solid.set(bool(arkz and row['solid']))
        self.solid_check.configure(state='normal' if arkz else 'disabled')

    def show_error(self, error):
        from . import i18n
        messagebox.showerror('Story Character Weapons', '\n'.join(i18n.tr(line) for line in str(error).split('\n')), parent=self.window)

    def done(self, message):
        self.fill_tree(self.card);self.select();self.status.set(message)
        if self.on_done:
            self.on_done(True)

    def give(self):
        sel = self.picker.curselection()
        if self.card is None or not sel:
            return
        card, name, code = self.shown[sel[0]]
        try:
            sw.set_weapon(self.project, self.card, card)
        except FormatError as error:
            self.show_error(error);return
        self.done(f"{self.rows[self.card]['name']} now holds {name} (one Undo step).")

    def no_weapon(self):
        if self.card is None:
            return
        try:
            sw.set_weapon(self.project, self.card, 'none')
        except FormatError as error:
            self.show_error(error);return
        self.done(f"{self.rows[self.card]['name']} now holds no weapon (one Undo step).")

    def set_solid(self):
        if self.card is None:
            return
        want = bool(self.solid.get())
        try:
            sw.set_solid(self.project, self.card, want)
        except FormatError as error:
            self.show_error(error);self.update_buttons();return
        name = self.rows[self.card]['name']
        self.done(f"{name}'s items now show their real materials (one Undo step)." if want else
                  f"{name}'s items have the game's hologram look again (one Undo step).")

    def restore(self):
        if self.card is None:
            return
        try:
            sw.restore(self.project, self.card)
        except FormatError as error:
            self.show_error(error);return
        self.done(f"{self.rows[self.card]['name']} holds the game's weapon again.")
