"""Edit COM Decks window (Battles tab tool): the decks a player picks for a COM seat in Free Battle and at online
battle tables. Stock decks can be changed, hidden and restored; new decks join a Story Character's folder after the
stock ones. Apply stores the selected deck in caelum_com_decks.txt (com_decks.py) as one Undo step."""

import tkinter as tk
from tkinter import ttk, messagebox

from . import com_decks as cd
from .formats import FormatError
from .scroll_frame import add_scrollbars

INTRO = ('These are the decks a player picks for a COM seat in Free Battle and at online battle tables: 180 decks in '
         'folders, one folder per Story Character. Change a deck, hide it, or add new decks (a folder holds up to 64 '
         'with Caelum, 12 in the original game). A pick sends the whole deck, so other players need no modpack. Caelum '
         'reads these changes from the modpack once its COM deck support is installed; until then the game keeps its '
         'own decks. Online, Caelum uses them only from a modpack the server provides.')
UNLOCK_NOTE = ('A deck is listed once its unlock condition is met and the player owns its Story Character. Each stock '
               'deck has its own condition; a new deck can share one, or be available from the start.')


class ComDeckWindow:
    def __init__(self, root, report, project, on_done=None):
        if project is None:
            raise FormatError('Open or create a project first: the COM decks are part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        self.records = cd.card_table(report, project)
        self.characters = cd.characters(report, project, self.records)
        self.side_of = {sc: side for sc, _, side in self.characters}
        self.sc_name = {sc: name for sc, name, _ in self.characters}
        self.ais = cd.personalities()
        self.stock = cd.stock_decks(report, project)
        self.number = None
        self.cards = []
        self.window = window = tk.Toplevel(root)
        window.title('Edit COM Decks')
        from . import uistate
        uistate.center(window, 1180, 760, (1000, 620));window.minsize(1000, 620)
        window.columnconfigure(0, weight=1);window.rowconfigure(1, weight=1)
        ttk.Label(window, text=INTRO, wraplength=1130, justify='left', padding=(12, 10, 12, 6)).grid(row=0, column=0, sticky='ew')
        body = ttk.Frame(window, padding=(12, 4));body.grid(row=1, column=0, sticky='nsew')
        body.columnconfigure(0, weight=2);body.columnconfigure(1, weight=3);body.rowconfigure(0, weight=1)
        # left: folders and decks
        left = ttk.Frame(body);left.grid(row=0, column=0, sticky='nsew', padx=(0, 10))
        left.columnconfigure(0, weight=1);left.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(left, columns=('state',), show='tree headings', selectmode='browse')
        self.tree.heading('#0', text='Story Character / deck');self.tree.heading('state', text='State')
        self.tree.column('#0', width=270);self.tree.column('state', width=110, stretch=False)
        bar = ttk.Scrollbar(left, orient='vertical', command=self.tree.yview);self.tree.configure(yscrollcommand=bar.set)
        self.tree.grid(row=0, column=0, sticky='nsew');bar.grid(row=0, column=1, sticky='ns')
        add_scrollbars(self.tree, vertical=bar)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.select())
        tools = ttk.Frame(left);tools.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(6, 0))
        self.buttons = {}
        for label, command in (('New Deck', self.new_deck), ('Remove', self.remove), ('Hide', self.toggle_hidden),
                               ('Restore', self.restore)):
            b = ttk.Button(tools, text=label, command=command);b.pack(side='left', padx=(0, 6))
            self.buttons[label] = b
        # right: the selected deck
        right = ttk.Frame(body);right.grid(row=0, column=1, sticky='nsew')
        right.columnconfigure(1, weight=1);right.rowconfigure(5, weight=1)
        ttk.Label(right, text='Name:').grid(row=0, column=0, sticky='w')
        self.name = tk.StringVar()
        self.name_box = ttk.Entry(right, textvariable=self.name, width=30);self.name_box.grid(row=0, column=1, sticky='w', pady=2)
        ttk.Label(right, text='Story Character:').grid(row=1, column=0, sticky='w')
        self.sc_box = ttk.Combobox(right, state='readonly', width=36,
                                   values=[f"{sc} · {name} ({'Hunters' if side == cd.HUNTERS else 'Arkz'})" for sc, name, side in self.characters])
        self.sc_box.grid(row=1, column=1, sticky='w', pady=2);self.sc_box.bind('<<ComboboxSelected>>', lambda e: self.sc_changed())
        ttk.Label(right, text='AI personality:').grid(row=2, column=0, sticky='w')
        self.ai_box = ttk.Combobox(right, state='readonly', width=36);self.ai_box.grid(row=2, column=1, sticky='w', pady=2)
        self.ai_box.bind('<<ComboboxSelected>>', lambda e: self.recheck())
        ttk.Label(right, text='Available:').grid(row=3, column=0, sticky='w')
        self.unlock_box = ttk.Combobox(right, state='readonly', width=48,
                                       values=['From the start'] + [f"With stock deck {d['number']}: {d['name']}" for d in self.stock])
        self.unlock_box.grid(row=3, column=1, sticky='w', pady=2)
        ttk.Label(right, text=UNLOCK_NOTE, foreground='#555', wraplength=620, justify='left').grid(row=4, column=0, columnspan=2, sticky='w', pady=(0, 6))
        cards = ttk.Frame(right);cards.grid(row=5, column=0, columnspan=2, sticky='nsew')
        cards.columnconfigure(0, weight=1);cards.columnconfigure(2, weight=1);cards.rowconfigure(1, weight=1)
        ttk.Label(cards, text='The deck\'s 30 cards:').grid(row=0, column=0, sticky='w')
        self.slots = tk.Listbox(cards, height=16, exportselection=False, activestyle='none')
        sbar = ttk.Scrollbar(cards, orient='vertical', command=self.slots.yview);self.slots.configure(yscrollcommand=sbar.set)
        self.slots.grid(row=1, column=0, sticky='nsew');sbar.grid(row=1, column=1, sticky='ns')
        add_scrollbars(self.slots, vertical=sbar)
        pick = ttk.Frame(cards);pick.grid(row=0, column=2, rowspan=2, sticky='nsew', padx=(10, 0))
        pick.columnconfigure(0, weight=1);pick.rowconfigure(2, weight=1)
        ttk.Label(pick, text='Cards this Story Character can use:').grid(row=0, column=0, sticky='w')
        self.search = tk.StringVar();self.search.trace_add('write', lambda *a: self.fill_picker())
        ttk.Entry(pick, textvariable=self.search).grid(row=1, column=0, columnspan=2, sticky='ew', pady=(0, 4))
        self.picker = tk.Listbox(pick, height=14, exportselection=False, activestyle='none')
        pbar = ttk.Scrollbar(pick, orient='vertical', command=self.picker.yview);self.picker.configure(yscrollcommand=pbar.set)
        self.picker.grid(row=2, column=0, sticky='nsew');pbar.grid(row=2, column=1, sticky='ns')
        add_scrollbars(self.picker, vertical=pbar)
        self.picker.bind('<Double-Button-1>', lambda e: self.put_card())
        move = ttk.Frame(cards);move.grid(row=2, column=0, columnspan=3, sticky='w', pady=(6, 0))
        self.put_button = ttk.Button(move, text='Put Card in Slot', command=self.put_card);self.put_button.pack(side='left')
        ttk.Button(move, text='Sort Cards', command=self.sort_cards).pack(side='left', padx=6)
        self.problems = ttk.Label(right, foreground='#a00', wraplength=620, justify='left')
        self.problems.grid(row=6, column=0, columnspan=2, sticky='w', pady=(6, 0))
        foot = ttk.Frame(window, padding=(12, 6, 12, 10));foot.grid(row=2, column=0, sticky='ew')
        self.status = tk.StringVar()
        ttk.Label(foot, textvariable=self.status, foreground='#555').pack(side='left')
        ttk.Button(foot, text='Close', command=window.destroy).pack(side='right')
        self.apply_button = ttk.Button(foot, text='Apply', command=self.apply);self.apply_button.pack(side='right', padx=6)
        self.fill_tree()
        self.update_buttons()

    # ---- list ----
    def rows(self):
        return cd.decks(self.report, self.project)

    def fill_tree(self, select=None):
        self.tree.delete(*self.tree.get_children())
        rows = self.rows()
        self.by_number = {r['number']: r for r in rows}
        grouped = {}
        for row in rows:
            grouped.setdefault(row['sc'], []).append(row)
        for sc, name, side in self.characters:
            listed = [r for r in grouped.get(sc, []) if not r['hidden']]
            folder = self.tree.insert('', 'end', iid=f'sc{sc}', text=f"{name} ({'Hunters' if side == cd.HUNTERS else 'Arkz'})",
                                      values=(f"{len(listed)} / {cd.FOLDER_CAP}",), open=False)
            for row in grouped.get(sc, []):
                state = ('hidden' if row['hidden'] else 'new' if row['new'] else 'edited' if row['edited'] else '')
                self.tree.insert(folder, 'end', iid=f"d{row['number']}", text=f"{row['number']} · {row['name']}", values=(state,))
        if select is not None and self.tree.exists(f'd{select}'):
            self.tree.item(self.tree.parent(f'd{select}'), open=True)
            self.tree.selection_set(f'd{select}');self.tree.see(f'd{select}')

    def selected_number(self):
        sel = self.tree.selection()
        return int(sel[0][1:]) if sel and sel[0].startswith('d') else None

    def select(self):
        number = self.selected_number()
        self.number = number
        if number is None:
            self.update_buttons();return
        row = self.by_number[number]
        self.name.set(row['name'])
        self.sc_box.current(next(i for i, (sc, _, _) in enumerate(self.characters) if sc == row['sc']))
        self.fill_ai(row['ai'])
        self.unlock_box.current(0 if row['unlock'] == 'always' else 1 + row['unlock'])
        self.cards = list(row['cards'])
        self.fill_slots();self.fill_picker();self.recheck();self.update_buttons()

    def update_buttons(self):
        from . import uistate
        row = self.by_number.get(self.number) if self.number is not None else None
        uistate.set_enabled(self.buttons['Remove'], bool(row and row['new']))
        uistate.set_enabled(self.buttons['Hide'], bool(row and not row['new']))
        uistate.set_enabled(self.buttons['Restore'], bool(row and not row['new'] and (row['edited'] or row['hidden'])))
        self.buttons['Hide'].configure(text='Show' if row and row['hidden'] else 'Hide')
        uistate.set_enabled(self.apply_button, row is not None)
        uistate.set_enabled(self.put_button, row is not None)

    # ---- form ----
    def current_sc(self):
        i = self.sc_box.current()
        return self.characters[i][0] if i >= 0 else None

    def fill_ai(self, value=None):
        side = self.side_of.get(self.current_sc())
        self.ai_choices = [(i, name) for i, s, name in self.ais if s == side]
        self.ai_box.configure(values=[f"{i} · {name}" for i, name in self.ai_choices])
        index = next((k for k, (i, _) in enumerate(self.ai_choices) if i == value), 0)
        if self.ai_choices:
            self.ai_box.current(index)

    def sc_changed(self):
        self.fill_ai(self.form_ai());self.fill_slots();self.fill_picker();self.recheck()

    def form_ai(self):
        i = self.ai_box.current()
        return self.ai_choices[i][0] if 0 <= i < len(getattr(self, 'ai_choices', [])) else None

    def form_unlock(self):
        i = self.unlock_box.current()
        return 'always' if i <= 0 else self.stock[i - 1]['unlock']

    def form(self):
        return {'sc': self.current_sc(), 'ai': self.form_ai(), 'cards': list(self.cards), 'unlock': self.form_unlock(),
                'name': self.name.get().strip()}

    def label(self, card):
        record = self.records.get(card)
        if record is None:
            return f"{card} · ?"
        from .cards import TYPES
        kind = TYPES[record[0x44]] if record[0x44] < len(TYPES) else str(record[0x44])
        return f"{card} · {cd.card_name(record)} ({kind})"

    def fill_slots(self):
        keep = self.slots.curselection()
        self.slots.delete(0, 'end')
        sc = self.current_sc()
        for k, card in enumerate(self.cards):
            ok = sc is not None and cd.card_problem(self.records, card, sc) is None
            self.slots.insert('end', f"{k + 1:2d}. {self.label(card)}" + ('' if ok else '   ✗'))
        if keep:
            self.slots.selection_set(keep[0]);self.slots.see(keep[0])

    def fill_picker(self):
        self.picker.delete(0, 'end')
        sc = self.current_sc()
        if sc is None:
            return
        text = self.search.get().strip().lower()
        self.picker_cards = []
        for card in sorted(self.records):
            if cd.card_problem(self.records, card, sc) is not None:
                continue
            label = self.label(card)
            if text and text not in label.lower():
                continue
            self.picker_cards.append(card);self.picker.insert('end', label)

    def put_card(self):
        slot, pick = self.slots.curselection(), self.picker.curselection()
        if not slot or not pick:
            self.status.set('Select a slot on the left and a card on the right.');return
        self.cards[slot[0]] = self.picker_cards[pick[0]]
        self.fill_slots();self.recheck()
        if slot[0] + 1 < len(self.cards):
            self.slots.selection_clear(0, 'end');self.slots.selection_set(slot[0] + 1);self.slots.see(slot[0] + 1)

    def sort_cards(self):
        self.cards.sort();self.fill_slots();self.recheck()

    def recheck(self):
        if self.number is None:
            self.problems.configure(text='');return
        deck = self.form()
        if deck['sc'] is None or deck['ai'] is None:
            return
        found = cd.problems(deck, self.records, {sc for sc, _, _ in self.characters}, cd.deck_check(self.project))
        try:
            cd.check_name(deck['name'])
        except FormatError as error:
            found.insert(0, (True, str(error)))
        from . import i18n   # line by line: the tables hold each problem, not the joined text
        lines = [('✗ ' if f else '! ') + i18n.tr(t) for f, t in found[:6]]
        if len(found) > 6:
            lines.append(i18n.tr(f"… {len(found) - 6} more"))
        self.problems.configure(text='\n'.join(lines))

    # ---- actions ----
    def show_error(self, error):
        """An error, translated line by line (a deck error is two texts: the deck, then the problem)."""
        from . import i18n
        messagebox.showerror('Edit COM Decks', '\n'.join(i18n.tr(line) for line in str(error).split('\n')), parent=self.window)

    def done(self, select=None, message=''):
        self.fill_tree(select);self.select();self.status.set(message)
        if self.on_done:
            self.on_done(True)

    def apply(self):
        if self.number is None:
            return
        try:
            cd.set_deck(self.project, self.number, self.form())
        except FormatError as error:
            self.show_error(error);return
        self.done(self.number, f"Deck {self.number} applied (one Undo step).")

    def new_deck(self):
        base = self.form() if self.number is not None else None
        if base is None:
            sc, _, side = self.characters[0]
            source = next(d for d in self.stock if d['sc'] == sc)
            base = {'sc': sc, 'ai': source['ai'], 'cards': list(source['cards']), 'unlock': 'always', 'name': ''}
        base = dict(base, unlock='always', name='New deck')
        try:
            number = cd.add_deck(self.project, base)
        except FormatError as error:
            self.show_error(error);return
        self.done(number, f"New deck {number} added: a copy of the selected deck. Change it and press Apply.")

    def remove(self):
        if self.number is None:
            return
        if not messagebox.askyesno('Edit COM Decks', f"Remove deck {self.number}? (Undo brings it back.)", parent=self.window):
            return
        try:
            cd.remove_deck(self.project, self.number)
        except FormatError as error:
            self.show_error(error);return
        self.number = None
        self.done(None, 'Deck removed.')

    def toggle_hidden(self):
        if self.number is None:
            return
        row = self.by_number[self.number]
        try:
            cd.set_hidden(self.project, self.number, not row['hidden'])
        except FormatError as error:
            self.show_error(error);return
        self.done(self.number, 'Deck shown again.' if row['hidden'] else 'Deck hidden: the game will not list it.')

    def restore(self):
        if self.number is None:
            return
        try:
            cd.restore(self.project, self.number)
        except FormatError as error:
            self.show_error(error);return
        self.done(self.number, 'Deck restored to the game\'s own.')
