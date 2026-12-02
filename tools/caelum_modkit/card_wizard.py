"""New Card wizard (Cards tab tool): makes a card the original game never had, from a stock card.

A new Story Character starts from one of the 24 Story Character cards (new_cards.story_bases): its Picture page also
takes the Large Portrait and the Strip Icon of the deck editor, its Model page a single custom model (story_chars), and
"Auto-unlock new character" (on by default) gives the card to the player, since no stock quest rewards it.

Steps: welcome (this project's new cards, with Remove), base card, number and name, stats and rarity, card text,
picture (optional), model (a creature's own figure model, figure_skins; optional), summary. Finish stores the card through new_cards.add (one Undo step; a picture is a second
step through card_art). Everything the game needs is described in new_cards.
"""

from .scroll_frame import add_scrollbars
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from . import cards, card_text, new_cards
from .formats import FormatError

STEPS = ('Welcome', 'Base card', 'Number and name', 'Stats and Abilities', 'Text', 'Picture', 'Model', 'Sounds', 'Summary')
SIDEBAR = '#22344f'
PAGE_BREAK = '----- next page -----'


class CardWizard:
    def __init__(self, root, report, project, on_done=None):
        if project is None:raise FormatError('Open or create a project first: a new card is part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        self.table = new_cards.stock_table(project)
        self.records = new_cards.records_by_id(self.table)
        self.window = window = tk.Toplevel(root)
        window.title('New Card')
        from . import uistate
        # Tall enough for the Stats and Abilities page of a card with three long ability descriptions (PAL: 481 px).
        uistate.center(window, 900, 660, (780, 600));window.minsize(780, 600)
        window.columnconfigure(1, weight=1);window.rowconfigure(0, weight=1)
        side = tk.Frame(window, background=SIDEBAR, width=190);side.grid(row=0, column=0, sticky='ns');side.pack_propagate(False)
        window.columnconfigure(0, minsize=190)
        tk.Label(side, text='New Card', fg='white', bg=SIDEBAR, font=('TkDefaultFont', 13, 'bold'), anchor='w').pack(fill='x', padx=14, pady=(18, 14))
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
        # choices
        self.base = None
        self.filter = tk.StringVar()
        free = new_cards.free_ids(project, self.table)
        self.number = tk.StringVar(value=str(next((i for i in free if i >= 740), free[0] if free else '')))
        self.name_en, self.short_en = tk.StringVar(), tk.StringVar()
        self.name_jp, self.short_jp = tk.StringVar(), tk.StringVar()
        self.stats = {k: tk.StringVar() for k in ('cost', 'hp', 'ap', 'tp', 'mv')}
        self.rarity = tk.StringVar()
        self.keep = {}                # base ability slot position -> BooleanVar (Stats and Abilities: kept on the new card)
        self.shown_dropped = []       # the left-out abilities the Text page's default text was made for
        self.text_en = None
        self.text_value = None
        self.picture = tk.StringVar()
        self.large_picture, self.strip_picture = tk.StringVar(), tk.StringVar()   # a new Story Character's other artwork
        self.deck_picture = tk.StringVar()
        self.unlock = tk.BooleanVar(value=True)                                   # "Auto-unlock new character"
        self.story_model = None       # story_chars.plan result: a new Story Character's own single model
        self.story_look = None        # story_chars.appearance_source: another named character's appearance record
        self.characters = None        # character_catalog.build, made when the Model page of a Story Character opens
        self.story_ids = {card for card, _, _ in new_cards.story_bases(project, self.table)}
        self.skin = None              # {'bml', 'model'}: the new creature's own figure model (figure_skins)
        self.skin_options = None      # (base card, [options] or FormatError) once listed
        self.imported_skin = None     # a model imported for this card (figure_skins.import_model)
        self.sounds = {}              # sound id -> replacement {id | mute | file, object} (card_sounds)
        self.sound_play = None        # (player, temporary folder, sound id) while the Sounds page's Play runs
        window.bind('<Destroy>', lambda event: self.stop_sound() if event.widget is window else None, add='+')
        self.skin_results = {}        # base card -> options or FormatError, set by the list_skins worker threads
        self.skin_listing = set()     # base cards being listed
        self.step = 0
        self.show()

    # ---- navigation
    def go(self, delta):
        try:
            if delta > 0:self.check_step()
        except FormatError as error:
            messagebox.showerror('New Card', str(error), parent=self.window);return
        self.save_step()
        if delta > 0 and STEPS[self.step] == 'Base card' and not self.is_story():
            self.list_skins()   # the Model page's list: started once the base card is chosen, not per list movement
        self.step = max(0, min(len(STEPS) - 1, self.step + delta))
        self.show()

    def stop_sound(self):
        """Stop the Sounds page's Play; True when something was playing."""
        if not self.sound_play:return False
        player, folder, _ = self.sound_play;self.sound_play = None
        try:player.close()
        except Exception:pass
        folder.cleanup()
        return True

    def show(self):
        self.stop_sound()   # leaving a page stops its sound
        for i, label in enumerate(self.step_labels):
            label.configure(fg='white' if i == self.step else '#c9d3e3', font=('TkDefaultFont', 10, 'bold' if i == self.step else 'normal'))
        if self.content is not None:self.content.destroy()
        self.content = ttk.Frame(self.body);self.content.grid(row=1, column=0, sticky='nsew');self.content.columnconfigure(1, weight=1)
        self.heading.configure(text=STEPS[self.step])
        getattr(self, 'page_' + STEPS[self.step].lower().replace(' ', '_'))(self.content)
        self.back.state(['!disabled'] if self.step else ['disabled'])
        self.next.state(['!disabled'] if self.step < len(STEPS) - 1 else ['disabled'])
        self.finish.state(['!disabled'] if self.step == len(STEPS) - 1 else ['disabled'])

    def check_step(self):
        name = STEPS[self.step]
        if name == 'Base card' and self.base is None:raise FormatError('Choose the card the new card starts from')
        if name == 'Number and name':
            if not self.number.get().isdigit():raise FormatError('Choose a card number')
            if not self.name_en.get().strip():raise FormatError('Give the card an English name')
            self.card()   # names are checked by make_record
        if name == 'Stats and Abilities':self.card()

    def save_step(self):
        if self.text_en is not None and self.text_en.winfo_exists():
            self.text_value = self.text_en.get('1.0', 'end-1c')
        box = getattr(self, 'skin_box', None)
        if box is not None and box.winfo_exists() and box.curselection():
            self.skin = self.skin_rows[box.curselection()[0]]

    def is_story(self):
        """Whether the new card is a Story Character (its base card is one)."""
        return self.base in self.story_ids

    # ---- inputs with the game's limits, enforced while typing
    def limited(self, parent, var, size, encoding, width):
        """An Entry that refuses text longer than `size` bytes in `encoding` (the record's field size minus its NUL),
        or with characters the encoding lacks."""
        def ok(text):
            try:return len(text.encode(encoding, 'strict')) <= size and (text == '' or text.isprintable())
            except UnicodeError:return False
        return ttk.Entry(parent, textvariable=var, width=width, validate='key', validatecommand=(parent.register(ok), '%P'))

    def digits(self, parent, var, size, width=8):
        """An Entry that takes at most `size` digits."""
        ok = lambda text: text == '' or (text.isdigit() and len(text) <= size)
        return ttk.Entry(parent, textvariable=var, width=width, validate='key', validatecommand=(parent.register(ok), '%P'))

    # ---- pages
    def page_welcome(self, f):
        ttk.Label(f, wraplength=620, justify='left', text=(
            'A new card starts as a copy of a stock card - same type, effects, range and battle look - with its own '
            'number, name, stats, text and picture. The game keeps up to 51 new cards (card numbers 1-751 that the disc '
            'does not use). Caelum shows a new item with its stock card\'s 3D model; a new creature can take another '
            'model with the same skeleton (the Model step), such as an Episode I/II model the game never uses. A new '
            'Story Character starts from one of the 24 Story Character cards and gets its own row in the deck editor\'s '
            'character list, with its own pictures and, if you import one, its own model.\n\n'
            'New cards are offline content: online play uses the stock cards. To get a new card, win it in battle '
            '(it drops like other cards of its rarity) or use Caelum\'s Debug menu > Battle > Give card while testing.')
            ).grid(row=0, column=0, columnspan=2, sticky='w')
        made = new_cards.load(self.project)
        ttk.Label(f, text=f"This project's new cards ({len(made)}):").grid(row=1, column=0, sticky='w', pady=(14, 4))
        box = tk.Listbox(f, height=8, activestyle='none');box.grid(row=2, column=0, columnspan=2, sticky='nsew')
        add_scrollbars(box)
        for c in made:box.insert('end', f"#{c['id']}  {c['name_en']}  (from #{c['base']} {cards.name(self.records[c['base']])})")
        def remove():
            if not box.curselection():return
            card = made[box.curselection()[0]]
            new_cards.remove(self.project, card['id'])
            if self.on_done:self.on_done(None)
            self.show()
        ttk.Button(f, text='Remove selected', command=remove).grid(row=3, column=0, sticky='w', pady=6)

    def page_base_card(self, f):
        ttk.Label(f, text='Start from:').grid(row=0, column=0, sticky='w')
        entry = ttk.Entry(f, textvariable=self.filter);entry.grid(row=0, column=1, sticky='ew', padx=(6, 0))
        box = tk.Listbox(f, height=18, activestyle='none', exportselection=False);box.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=6)
        bar = ttk.Scrollbar(f, orient='vertical', command=box.yview);bar.grid(row=1, column=2, sticky='ns', pady=6)
        add_scrollbars(box, vertical=bar)
        box.configure(yscrollcommand=bar.set)
        f.rowconfigure(1, weight=1)
        rows = new_cards.base_cards(self.project, self.table) + new_cards.story_bases(self.project, self.table)
        def fill(*_):
            box.delete(0, 'end');self.shown = []
            text = self.filter.get().strip().lower()
            for card, name, kind in rows:
                if text and text not in name.lower() and not str(card).startswith(text) and text not in kind.lower():continue
                self.shown.append(card);box.insert('end', f'#{card:03d}  {name}  ({kind})')
                if card == self.base:box.selection_set('end');box.see('end')
        def pick(_):
            if box.curselection():
                self.choose_base(self.shown[box.curselection()[0]])
        self.filter.trace_add('write', fill);box.bind('<<ListboxSelect>>', pick);fill()

    @staticmethod
    def size(key):
        """Bytes a name field holds (its record size minus the terminating NUL)."""
        return cards.NAMES[key][1] - 1

    def choose_base(self, card):
        if card != self.base:
            self.reset_from_base()   # a different template (Back, then another card): the later pages start again
        self.base = card
        self.load_base()             # cheap: the record's values; the Model page's list starts on Next (go)

    def reset_from_base(self):
        """Forget what the later pages took from the previous base card (names, stats, rarity, text, model)."""
        for var in (self.name_en, self.short_en, self.name_jp, self.short_jp, self.rarity, *self.stats.values()):
            var.set('')
        self.text_value = None
        self.keep = {}
        self.shown_dropped = []
        self.skin = None
        self.imported_skin = None
        self.sounds = {}
        self.story_model = None
        self.story_look = None

    def load_base(self):
        record = self.records[self.base]
        if not self.keep:   # every ability of the base card is kept until the user unticks it
            self.keep = {i: tk.BooleanVar(value=True) for i, slot in enumerate(cards.effect_slots(record)) if cards.active_effect(slot)}
        values = cards.values(record)
        for k, v in values.items():self.stats[k].set(str(v))
        self.rarity.set(str(record[new_cards.RARITY_AT]))
        names = cards.names(record)
        if not self.name_en.get():self.name_en.set(('New ' + names['name_en'])[:self.size('name_en')])
        if not self.short_en.get():self.short_en.set(names['short_en'][:self.size('short_en')])
        self.text_value = None

    def page_number_and_name(self, f):
        free = new_cards.free_ids(self.project, self.table)
        rows = (('Card number', ttk.Combobox(f, textvariable=self.number, values=[str(i) for i in free], width=8, state='readonly')),
                ('English name (19 letters)', self.limited(f, self.name_en, self.size('name_en'), 'ascii', 30)),
                ('Short English name (7 letters)', self.limited(f, self.short_en, self.size('short_en'), 'ascii', 12)),
                ('Japanese name (optional, 31 full-width)', self.limited(f, self.name_jp, self.size('name_jp'), 'shift_jis', 30)),
                ('Short Japanese name (optional, 5 full-width)', self.limited(f, self.short_jp, self.size('short_jp'), 'shift_jis', 12)))
        for i, (label, widget) in enumerate(rows):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky='w', pady=4);widget.grid(row=i, column=1, sticky='w', padx=8)
        ttk.Label(f, foreground='#555', wraplength=600, justify='left', text=(
            'Free numbers are the ones the disc does not use (1-751). Without a Japanese name the card keeps the base '
            'card\'s Japanese name.')).grid(row=len(rows), column=0, columnspan=2, sticky='w', pady=(10, 0))
        if self.is_story():
            self.unlock_check = ttk.Checkbutton(f, text='Auto-unlock new character', variable=self.unlock)
            self.unlock_check.grid(row=len(rows) + 1, column=0, columnspan=2, sticky='w', pady=(14, 0))
            ttk.Label(f, foreground='#555', wraplength=600, justify='left', text=(
                'Enable this to automatically unlock the new character in the Deck Editor, so you can use them '
                'when creating new decks and then battle with them. Disable if you intend to use or provide the Story '
                'Character solely through a quest instead.'
                )).grid(row=len(rows) + 2, column=0, columnspan=2, sticky='w', padx=(22, 0))

    def dropped(self):
        """Base slot positions of the abilities the new card leaves out."""
        return sorted(i for i, var in self.keep.items() if not var.get())

    def base_pages(self):
        """The base card's raw English text pages (the project's), or []."""
        asset = next((a for a in new_cards.text_assets(self.report) if card_text.language(a) == 'E'), None)
        if asset is None:return []
        try:return list(card_text.records(self.project.text_bytes(asset['id']))[self.base - 1][2])
        except (FormatError, IndexError):return []

    def ability_rows(self):
        """[(base slot position, name, description, magnitude note)] of the base card's abilities, named from its
        English text where that lists one name per ability, else by the ability's effect number."""
        from . import card_abilities
        record = self.records[self.base]
        pages = self.base_pages()
        names = card_abilities.slot_names(record, pages[0] if pages else None)
        descriptions = card_abilities.ability_descriptions(pages) if pages else {}
        rows = []
        for i, slot in enumerate(cards.effect_slots(record)):
            if not cards.active_effect(slot):continue
            # Where the text does not list one name per ability (a card whose ability takes two slots), the slot is
            # named by its effect and the stock abilities that use it.
            name = names.get(i) or f'Ability {i + 1}: {card_abilities.effect_label(slot[1], self.effect_users())}'
            magnitude = cards.magnitude(slot)
            rows.append((i, name, descriptions.get(names.get(i), ''), f'strength {magnitude}' if magnitude else ''))
        return rows

    def effect_users(self):
        """card_abilities.effect_users of the project's card table and English text (made once)."""
        if getattr(self, '_effect_users', None) is None:
            from . import card_abilities
            asset = next((a for a in new_cards.text_assets(self.report) if card_text.language(a) == 'E'), None)
            try:
                self._effect_users = card_abilities.effect_users(self.table, card_text.records(self.project.text_bytes(asset['id']))) if asset else {}
            except FormatError:
                self._effect_users = {}
        return self._effect_users

    def abilities_changed(self):
        """A tick changed: the Text page starts again from the base card's text for the new choice, unless the user
        has changed the text since."""
        if self.text_value is not None and self.text_value == self.default_text(self.shown_dropped):
            self.text_value = None
        self.shown_dropped = self.dropped()

    def page_stats_and_abilities(self, f):
        record = self.records[self.base]
        rows = (('Cost (0-7)', 'cost'), ('HP', 'hp'), ('AP', 'ap'), ('TP', 'tp'), ('Movement', 'mv'))
        for i, (label, key) in enumerate(rows):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky='w', pady=4)
            self.digits(f, self.stats[key], 1 if key == 'cost' else 4).grid(row=i, column=1, sticky='w', padx=8)
            if key != 'cost':ttk.Label(f, foreground='#555', text=f"base card: {cards.stat_text(cards.values(record)[key])}").grid(row=i, column=2, sticky='w')
        ttk.Label(f, text='Rarity (1-11)').grid(row=len(rows), column=0, sticky='w', pady=4)
        self.digits(f, self.rarity, 2).grid(row=len(rows), column=1, sticky='w', padx=8)
        ttk.Label(f, foreground='#555', wraplength=640, justify='left', text=(
            'Stats use the stat editor\'s packed form: mode x 1000 + value (1xxx a value, 2xxx a bonus, 3xxx a penalty, '
            '999 variable, 0 none); movement 1000-1009. Rarity decides how often the card drops (4, 12-14 never drop).'
            )).grid(row=len(rows) + 1, column=0, columnspan=3, sticky='w', pady=(10, 0))
        # Abilities: which of the base card's abilities the new card keeps.
        box = ttk.LabelFrame(f, text='Abilities from the base card', padding=(10, 6))
        box.grid(row=len(rows) + 2, column=0, columnspan=3, sticky='we', pady=(14, 0))
        box.columnconfigure(0, weight=1)
        self.ability_checks = {}
        abilities = self.ability_rows()
        for n, (position, name, description, strength) in enumerate(abilities):
            check = ttk.Checkbutton(box, text=name, variable=self.keep[position], command=self.abilities_changed)
            check.grid(row=2 * n, column=0, sticky='w')
            self.ability_checks[position] = check
            detail = ' · '.join(part for part in (description, strength) if part)
            if detail:
                ttk.Label(box, text=detail, foreground='#555', wraplength=600, justify='left').grid(row=2 * n + 1, column=0, sticky='w', padx=(22, 0), pady=(0, 4))
        if abilities:
            note = ('Untick an ability to leave it out of the new card. The card\'s text follows: the Text page starts without '
                    'the abilities left out. The abilities you keep can be changed later (Card Stats, Edit Abilities…).')
        else:
            note = 'The base card has no abilities, so the new card has none.'
        ttk.Label(box, text=note, foreground='#555', wraplength=620, justify='left').grid(row=2 * len(abilities), column=0, sticky='w', pady=(4, 0))

    def default_text(self, dropped=None):
        asset = next((a for a in new_cards.text_assets(self.report) if card_text.language(a) == 'E'), None)
        if asset is None:return ''
        dropped = self.dropped() if dropped is None else dropped
        pages = new_cards.default_pages(self.project.text_bytes(asset['id']), 'E', self.base, self.name_en.get().strip(),
                                        {new_cards.DROPPED: dropped} if dropped else None, self.table)
        return f'\n{PAGE_BREAK}\n'.join(pages)

    def stock_lines_en(self):
        asset = next((a for a in new_cards.text_assets(self.report) if card_text.language(a) == 'E'), None)
        return card_text.stock_lines(self.project.text_bytes(asset['id']), 'E') if asset else frozenset()

    def page_text(self, f):
        ttk.Label(f, wraplength=640, justify='left', text=(
            'The card\'s English text pages (R in game). They start as the base card\'s pages with the new name. Keep '
            'the \\t formatting codes; pages are separated by the "' + PAGE_BREAK + '" lines. Other languages get the '
            'base card\'s pages with the new name. A line holds at most ' + card_text.limit_text('E') + ': longer lines run '
            'past the card.')).grid(row=0, column=0, columnspan=2, sticky='w')
        self.text_en = tk.Text(f, height=16, width=40, wrap='word', undo=True);self.text_en.grid(row=1, column=0, sticky='nsew', pady=6)
        f.columnconfigure(0, weight=1, uniform='text_page');f.columnconfigure(1, weight=1, uniform='text_page')   # 50 / 50
        f.rowconfigure(1, weight=1)
        self.text_en.insert('1.0', self.text_value if self.text_value is not None else self.default_text())
        self.shown_dropped = self.dropped()
        from . import text_preview
        self.text_preview = text_preview.Preview(f, 'Preview (approximate): colours and symbols as the game draws them', line_reset=True)
        self.text_preview.grid(row=1, column=1, sticky='nsew', padx=(8, 0), pady=6)
        text_preview.attach(self.text_en, self.text_preview)
        from . import line_limit   # lines past the card's text box: red, typing stops there
        self.line_note = tk.StringVar()
        ttk.Label(f, textvariable=self.line_note, foreground='#a33').grid(row=2, column=0, columnspan=2, sticky='w')
        line_limit.attach(self.text_en, lambda: 'E', self.line_note, ignore=(PAGE_BREAK,),
                          allowed=lambda: self.stock_lines_en())

    def page_picture(self, f):
        ttk.Label(f, wraplength=640, justify='left', text=(
            'Optional: a picture for the card (any size; it is fitted to the card\'s full art, thumbnail and big art). '
            'Without one the card shows the placeholder its number has on the disc.')).grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Entry(f, textvariable=self.picture, width=60).grid(row=1, column=0, sticky='ew', pady=8)
        choose = ttk.Button(f, text='Choose…', command=lambda: self.picture.set(filedialog.askopenfilename(
            parent=self.window, title='Card picture', filetypes=[('Pictures', '*.png *.jpg *.jpeg'), ('All files', '*.*')]) or self.picture.get()))
        choose.grid(row=1, column=1, padx=6)
        from . import card_art, uistate
        try:   # the sizes of the chosen card number's slots (no big art there: the full art is the largest)
            note = card_art.size_note(self.report, int(self.number.get()))
        except (ValueError, FormatError, OSError):
            note = card_art.size_note()
        uistate.tooltip(choose, note)
        ttk.Label(f, foreground='#555', wraplength=640, justify='left', text=note).grid(row=2, column=0, columnspan=2, sticky='w')
        if not self.is_story():
            return
        # A Story Character's other artwork: two of the deck editor's character select screen, one of its deck list.
        from . import story_chars
        w, h = story_chars.STRIP_SIZE
        dw, dh = story_chars.DECK_PICTURE
        for row, (var, title, text) in enumerate((
                (self.large_picture, 'Large Portrait', 'Optional: the full-body picture shown for the selected character '
                 '(512x512 with a transparent background; any other size is stretched into that square). Without one the '
                 'screen shows the placeholder of the card\'s number.'),
                (self.strip_picture, 'Strip Icon', f'Optional: the face strip of the character\'s row in the list ({w}x{h}; '
                 'any other size is resized to it). Without one the row shows the base character\'s strip.'),
                (self.deck_picture, 'Deck Image', f'Optional: the face on the tiles of the character\'s decks in the deck list '
                 f'({dw}x{dh}; any other size is resized to it). Without one it is made from the top of the card picture.'))):
            ttk.Label(f, text=title, font=('TkDefaultFont', 10, 'bold')).grid(row=3 + 3 * row, column=0, columnspan=2, sticky='w', pady=(14, 0))
            ttk.Entry(f, textvariable=var, width=60).grid(row=4 + 3 * row, column=0, sticky='ew', pady=4)
            ttk.Button(f, text='Choose…', command=lambda var=var, title=title: var.set(filedialog.askopenfilename(
                parent=self.window, title=title, filetypes=[('Pictures', '*.png *.jpg *.jpeg'), ('All files', '*.*')]) or var.get())
                ).grid(row=4 + 3 * row, column=1, padx=6)
            ttk.Label(f, foreground='#555', wraplength=640, justify='left', text=text).grid(row=5 + 3 * row, column=0, columnspan=2, sticky='w')

    def list_skins(self):
        """Start listing the models that fit the base card's figure in a worker thread (reading every candidate
        model's node tree takes several seconds); page_model shows "Loading" until it is done."""
        import threading
        from . import figure_skins
        base = self.base
        if base is None or base in self.skin_results or base in self.skin_listing:
            return
        self.skin_listing.add(base)
        def work():
            try:
                result = (base, figure_skins.options(self.report, base))
            except FormatError as error:
                result = (base, error)
            except Exception as error:   # a reader failure must not leave the page loading forever
                result = (base, FormatError(f'The model list could not be read: {error}'))
            self.skin_results[base] = result[1]
        threading.Thread(target=work).start()   # not a daemon: a disc read must not run while Python shuts down

    def page_model_story(self, f):
        """The Model page of a new Story Character, in two steps: 1. its appearance record (class, so battle motions and
        voice; and the look when no model is chosen), 2. optionally a model of its own for the whole body: an unused NPC
        model of the disc (story_chars.plan_disc) or an imported GLB (story_chars.plan). One model at most."""
        from . import story_chars
        ttk.Label(f, wraplength=640, justify='left', text=(
            'Two settings decide how the new Story Character looks in battle. 1. Appearance: who it is - its class (so '
            'its battle motions and voice) and, when you choose no model in step 2, its look (body parts, colours, '
            'proportions). 2. Model (optional): one model drawn for the whole body instead of that look. The card '
            'itself (type, stats, abilities) stays the base card\'s.')).grid(row=0, column=0, columnspan=2, sticky='w')
        try:
            self.story_characters()
            entries = [e for e in self.characters['records'] if e.get('table') in story_chars.APPEARANCE_TABLES]
        except (FormatError, OSError, KeyError, ValueError) as error:
            ttk.Label(f, foreground='#a33', wraplength=640, justify='left', text=f'The character list could not be read: {error}').grid(
                row=1, column=0, columnspan=2, sticky='w')
            return
        # 1. Appearance: the base character's record, or any named character's (class, parts, colours, proportions)
        ttk.Label(f, text='1. Appearance', font=('TkDefaultFont', 10, 'bold')).grid(row=1, column=0, columnspan=2, sticky='w', pady=(14, 4))
        labels = ["The base character's"] + [f"{e['name']}  ({e['table']} #{e['index']})" for e in entries]
        current = next((i + 1 for i, e in enumerate(entries) if self.story_look and (e['table'], e['index']) ==
                        (self.story_look['table'], self.story_look['index'])), 0)
        self.look_box = box = ttk.Combobox(f, values=labels, state='readonly', width=44)
        box.current(current);box.grid(row=2, column=0, sticky='w')
        def pick(_=None):
            index = box.current()
            look = story_chars.appearance_source(entries[index - 1]) if index > 0 else None
            if look == self.story_look:return
            self.story_look = look
            if self.story_model and self.story_model.get('disc'):   # the same NPC model, checked on the new body
                try:self.story_model = self.disc_plan(self.story_model['bml'])
                except FormatError:self.story_model = None
            elif self.story_model:
                self.story_model = None   # (an imported model was built on the other character's body)
            self.show()
        self.pick_look = pick
        box.bind('<<ComboboxSelected>>', pick)
        # 2. Model: none (the appearance's look), an unused NPC model of the disc, or an imported GLB - one of them
        ttk.Label(f, text='2. Model (optional: choose one)', font=('TkDefaultFont', 10, 'bold')).grid(
            row=3, column=0, columnspan=2, sticky='w', pady=(18, 4))
        kind = 'disc' if self.story_model and self.story_model.get('disc') else 'glb' if self.story_model else 'none'
        self.model_kind = choice = tk.StringVar(value=kind)
        models = ttk.Frame(f);models.grid(row=4, column=0, columnspan=2, sticky='w')
        try:
            self.disc_models = story_chars.disc_models(self.report, self.characters)
        except (FormatError, OSError, KeyError, ValueError):
            self.disc_models = []
        def use_none():
            if self.story_model is not None:self.story_model = None;self.show()
        self.model_radios = {}   # value -> Radiobutton (tests)
        self.model_radios['none'] = ttk.Radiobutton(models, text='None: draw the appearance chosen in step 1', variable=choice,
                                                    value='none', command=use_none)
        self.model_radios['none'].grid(row=0, column=0, columnspan=2, sticky='w')
        self.model_radios['disc'] = ttk.Radiobutton(models, text='An unused NPC model from the disc:', variable=choice, value='disc',
                                                    command=lambda: self.pick_disc_model())
        self.model_radios['disc'].grid(row=1, column=0, sticky='w', pady=(4, 0))
        disc_names = [n for n, _ in self.disc_models]
        self.disc_box = disc = ttk.Combobox(models, values=[label for _, label in self.disc_models], state='readonly', width=46)
        disc.grid(row=1, column=1, sticky='w', padx=(8, 0), pady=(4, 0))
        if kind == 'disc' and self.story_model['bml'] in disc_names:disc.current(disc_names.index(self.story_model['bml']))
        disc.bind('<<ComboboxSelected>>', lambda e: (choice.set('disc'), self.pick_disc_model()))
        if not self.disc_models:disc.state(['disabled'])
        def choose_glb():
            if kind != 'glb':
                self.import_story_model();self.show()   # (cancelled: the page shows the current model again)
        self.model_radios['glb'] = ttk.Radiobutton(models, text='My own model (glTF):', variable=choice, value='glb', command=choose_glb)
        self.model_radios['glb'].grid(row=2, column=0, sticky='w', pady=(4, 0))
        ttk.Button(models, text='Import a Model (glTF)…', command=self.import_story_model).grid(row=2, column=1, sticky='w', padx=(8, 0), pady=(4, 0))
        if self.story_model:
            source = 'Unused NPC model' if self.story_model.get('disc') else 'Imported'
            state = (f"{source}: {self.story_model.get('title', 'model')} ({self.story_model['triangles']:,} triangles, "
                     f"{self.story_model['bytes']:,} bytes)")
        else:
            state = "No model: the appearance from step 1 is drawn"
        ttk.Label(f, text=state, font=('TkDefaultFont', 10, 'bold')).grid(row=5, column=0, columnspan=2, sticky='w', pady=(10, 4))
        notes = list((self.story_model or {}).get('notes', ()))
        for n, note in enumerate(notes):
            ttk.Label(f, foreground='#555', wraplength=640, justify='left', text='• ' + note).grid(row=6 + n, column=0, columnspan=2, sticky='w')
        ttk.Label(f, foreground='#555', wraplength=640, justify='left', text=(
            'A model replaces how the whole body is drawn; the appearance still decides the class, battle motions and '
            'voice. An unused NPC model is drawn straight from the disc (nothing is copied into the modpack). An '
            'imported model is built on the appearance\'s body, so choose the appearance first: export that character '
            '(NPCs tab, Export glTF), change it in Blender and import the GLB here; it goes into the modpack as one new '
            'file.')).grid(row=6 + len(notes), column=0, columnspan=2, sticky='w', pady=(8, 0))

    def model_entry(self):
        """The character whose body a model must fit: the chosen appearance, else the base character."""
        from . import story_chars
        self.story_characters()
        if self.story_look:
            entry = next((e for e in self.characters['records'] if (e.get('table'), e.get('index')) ==
                          (self.story_look['table'], self.story_look['index'])), None)
        else:
            entry = story_chars.entry_of_card(self.characters, self.base)
        if entry is None:raise FormatError('The character\'s appearance record was not found on this disc')
        return entry

    def disc_plan(self, name):
        from . import story_chars
        return story_chars.plan_disc(self.report, self.characters, self.model_entry(), name, new_card=int(self.number.get()))

    def pick_disc_model(self):
        index = self.disc_box.current() if getattr(self, 'disc_box', None) is not None else -1
        if index < 0:return   # the radio button alone: the model is chosen in the list next to it
        self.window.configure(cursor='watch');self.window.update_idletasks()
        try:
            self.story_model = self.disc_plan(self.disc_models[index][0])
        except (FormatError, OSError, ValueError, KeyError) as error:
            messagebox.showerror('New Card', f'This model cannot be used: {error}', parent=self.window);return
        finally:
            self.window.configure(cursor='')
        self.show()

    def story_characters(self):
        """The disc's character catalog (cached per disc), read the first time it is needed."""
        if self.characters is None:
            from . import character_catalog
            self.window.configure(cursor='watch');self.window.update_idletasks()
            try:self.characters = character_catalog.build(self.report)
            finally:self.window.configure(cursor='')
        return self.characters

    def import_story_model(self):
        from . import character_catalog, story_chars
        path = filedialog.askopenfilename(parent=self.window, title='Import a model for the new Story Character',
                                          filetypes=[('glTF binary', '*.glb'), ('All files', '*.*')])
        if not path:return
        self.window.configure(cursor='watch');self.window.update_idletasks()
        try:
            entry = self.model_entry()   # the chosen appearance (else the base): the model is built on that body
            model = story_chars.plan(self.report, self.characters, entry, Path(path).read_bytes(), new_card=int(self.number.get()))
        except (FormatError, OSError, ValueError, KeyError) as error:
            messagebox.showerror('New Card', f'The model could not be imported: {error}', parent=self.window);return
        finally:
            self.window.configure(cursor='')
        model['title'] = Path(path).name
        self.story_model = model
        self.show()

    def page_model(self, f):
        if self.is_story():
            return self.page_model_story(f)
        if self.skin_options is None or self.skin_options[0] != self.base:
            if self.base in self.skin_results:
                done = self.skin_options = (self.base, self.skin_results[self.base])
                if isinstance(done[1], list) and self.skin and self.skin is not self.imported_skin and not any(
                        self.option_skin(o) == self.skin for o in done[1]):
                    self.skin = None
            else:
                self.list_skins()
                ttk.Label(f, wraplength=640, justify='left', text=(
                    'Finding the models that fit this creature\'s skeleton. This reads every candidate model on the '
                    'disc and takes a few seconds the first time.')).grid(row=0, column=0, columnspan=2, sticky='w')
                box = tk.Listbox(f, height=14, activestyle='none');box.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=6)
                add_scrollbars(box)
                box.insert('end', 'Loading list, please wait…');f.rowconfigure(1, weight=1)
                bar = ttk.Progressbar(f, mode='indeterminate', length=300);bar.grid(row=2, column=0, sticky='w');bar.start(12)
                base, step = self.base, self.step
                def poll():
                    try:
                        if not self.window.winfo_exists() or self.step != step or self.base != base:
                            return
                    except tk.TclError:
                        return
                    if base in self.skin_results:
                        self.show()
                    else:
                        self.window.after(150, poll)
                self.window.after(150, poll)
                return
        if isinstance(self.skin_options[1], FormatError):
            self.skin = None
            ttk.Label(f, wraplength=640, justify='left', text=(
                f'{self.skin_options[1]}.\n\nThe new card shows its base card\'s model (an item card shows the base item '
                'when equipped).')).grid(row=0, column=0, sticky='w')
            return
        choices = self.skin_options[1]
        from . import figure_skins
        item = figure_skins.is_item(self.report, self.base)
        ttk.Label(f, wraplength=640, justify='left', text=((
            'The model Caelum draws for the new item when a story character equips it: another item\'s model and '
            'texture (weapons of the same class first: the characters hold them the same way), or a model of your '
            'own. It goes into the modpack; the base card keeps its model.') if item else (
            'The model Caelum draws for the new creature on the board. It keeps the base card\'s animations, so only '
            'models with the same skeleton are listed: the Episode I/II models the game never uses first, then other '
            'creatures\' models. Caelum checks the skeleton again in game and falls back to the base card\'s model.'))
            ).grid(row=0, column=0, columnspan=2, sticky='w')
        box = tk.Listbox(f, height=14, activestyle='none', exportselection=False);box.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=6)
        add_scrollbars(box)
        f.rowconfigure(1, weight=1)
        box.insert('end', "The base card's model");rows = [None]
        if self.imported_skin:
            box.insert('end', f"Imported: {self.imported_skin.get('title', 'model')} (a new model, only in the pack)")
            rows.append(self.imported_skin)
        for o in choices:
            box.insert('end', o['label']);rows.append(self.option_skin(o))
        current = next((i for i, r in enumerate(rows) if r == self.skin), 0)
        box.selection_set(current);box.see(current)
        self.skin_box, self.skin_rows = box, rows   # read in save_step when the page is left
        def pick(_):
            if box.curselection():self.skin = rows[box.curselection()[0]]
        box.bind('<<ListboxSelect>>', pick)
        tools = ttk.Frame(f);tools.grid(row=2, column=0, columnspan=2, sticky='w')
        ttk.Button(tools, text='Export the Base Item (glTF)…' if item else 'Export the Base Creature (glTF)…',
                   command=self.export_base).pack(side='left')
        ttk.Button(tools, text='Import a Model (glTF)…', command=self.import_model).pack(side='left', padx=(8, 0))
        ttk.Label(f, foreground='#555', wraplength=640, justify='left', text=((
            'A new model of your own: export the base item, change it in Blender (keep it small: an item model has '
            'about 11 KB in game, as on the Items tab), then import the GLB. It goes into the modpack as two new files '
            '(the model and its texture file); nothing on the disc changes.') if item else (
            'A new model of your own: export the base creature, give it new geometry and textures in Blender on the '
            'same skeleton (keep its bones; weight the new mesh to them), then import the GLB. It is stored in this '
            'project and goes into the modpack as two new files (a BML and its texture file); nothing on the disc '
            'changes.' + ('' if choices else ' No other model on the disc has this creature\'s skeleton.')))
            ).grid(row=3, column=0, columnspan=2, sticky='w', pady=(6, 0))

    @staticmethod
    def option_skin(o):
        """The skin an option of figure_skins.options stands for."""
        return o['skin'] if 'skin' in o else {'bml': o['bml'], 'model': o['model']}

    def export_base(self):
        from . import figure_skins
        path = filedialog.asksaveasfilename(parent=self.window, title='Export the base model', defaultextension='.glb',
                                            initialfile=f'base_card_{self.base}.glb', filetypes=[('glTF binary', '*.glb')])
        if not path:return
        try:
            Path(path).write_bytes(figure_skins.export_base(self.report, self.project, self.base))
        except (FormatError, OSError) as error:
            messagebox.showerror('New Card', str(error), parent=self.window);return
        messagebox.showinfo('New Card', f'Saved {Path(path).name}: the base card\'s model, ready for Blender.', parent=self.window)

    def import_model(self):
        from . import figure_skins
        path = filedialog.askopenfilename(parent=self.window, title='Import a model for the new card',
                                          filetypes=[('glTF binary', '*.glb'), ('All files', '*.*')])
        if not path:return
        self.window.configure(cursor='watch');self.window.update_idletasks()
        try:
            skin = figure_skins.import_model(self.project, self.base, Path(path).read_bytes(), Path(path).name)
        except (FormatError, OSError, ValueError, KeyError) as error:
            messagebox.showerror('New Card', f'The model could not be imported: {error}', parent=self.window);return
        finally:
            self.window.configure(cursor='')
        self.imported_skin = self.skin = skin
        self.show()

    def page_sounds(self, f):
        from . import card_sounds
        try:
            rows = card_sounds.card_sounds(self.report, self.base)
        except FormatError as error:
            self.sounds = {}
            ttk.Label(f, wraplength=640, justify='left', text=f'{error}.').grid(row=0, column=0, sticky='w')
            return
        ttk.Label(f, wraplength=640, justify='left', text=(
            'The sounds the base creature\'s figure plays (attack, hit, defeat, steps: each from its class\'s code). '
            'Give the new card its own: another of the game\'s sound ids, silence, or a WAV file of your own (PCM, '
            'mono or stereo; it goes into the modpack). The base card keeps its sounds. Caelum plays the change. '
            'Play / Stop (or a double-click) plays what the new card will play for the selected sound.')
            ).grid(row=0, column=0, columnspan=2, sticky='w')
        tree = ttk.Treeview(f, columns=('id', 'from', 'now'), show='headings', height=9, selectmode='browse')
        for key, label, width in (('id', 'Sound', 110), ('from', 'Played by', 260), ('now', 'New card plays', 260)):
            tree.heading(key, text=label);tree.column(key, width=width, anchor='w')
        tree.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=6);f.rowconfigure(1, weight=1)
        add_scrollbars(tree)
        def label(sound):
            rep = self.sounds.get(sound)
            if not rep:return 'the same'
            return f"sound 0x{rep['id']:X}" if 'id' in rep else 'nothing (silent)' if rep.get('mute') else f"{rep.get('title', rep['file'])} (WAV)"
        def fill():
            tree.delete(*tree.get_children())
            for r in rows:
                tree.insert('', 'end', iid=str(r['id']), values=(f"0x{r['id']:X}", r['function'], label(r['id'])))
        fill()
        self.sound_tree = tree
        def chosen():
            sel = tree.selection()
            if not sel:
                messagebox.showinfo('New Card', 'Select a sound first.', parent=self.window);return None
            return int(sel[0])
        def use_wav():
            sound = chosen()
            if sound is None:return
            path = filedialog.askopenfilename(parent=self.window, title='A sound for the new card',
                                              filetypes=[('WAV sound', '*.wav'), ('All files', '*.*')])
            if not path:return
            try:
                name, digest = card_sounds.import_wav(self.project, Path(path).read_bytes())
            except (FormatError, OSError) as error:
                messagebox.showerror('New Card', str(error), parent=self.window);return
            self.sounds[sound] = {'file': name, 'object': digest, 'title': Path(path).name};fill();tree.selection_set(str(sound))
        def use_id():
            sound = chosen()
            if sound is None:return
            from tkinter import simpledialog
            text = simpledialog.askstring('New Card', 'Sound id to play instead (for example 0x38F21):', parent=self.window)
            if not text:return
            try:
                value = int(text.strip(), 0)
                if not 0 <= value <= 0xFFFFFFFF:raise ValueError
            except ValueError:
                messagebox.showerror('New Card', f'{text!r} is not a sound id', parent=self.window);return
            self.sounds[sound] = {'id': value};fill();tree.selection_set(str(sound))
        def mute():
            sound = chosen()
            if sound is not None:self.sounds[sound] = {'mute': True};fill();tree.selection_set(str(sound))
        def keep():
            sound = chosen()
            if sound is not None:self.sounds.pop(sound, None);fill();tree.selection_set(str(sound))
        def play():
            """What the new card plays for the selected sound: the game's own sound (card_sounds.sound_wav: the sound
            id's effect and its sample, as the project has it), the other sound id, or the WAV. Again on the same
            sound while it plays: stop."""
            sound = chosen()
            playing = self.sound_play and not self.sound_play[0].stopped() and self.sound_play[2]
            self.stop_sound()
            if sound is None or playing == sound:return
            rep = self.sounds.get(sound) or {}
            if rep.get('mute'):
                messagebox.showinfo('New Card', 'The new card plays nothing here (Silent).', parent=self.window);return
            self.window.configure(cursor='watch');self.window.update_idletasks()
            try:
                data = (self.project.object(rep['object']) if rep.get('object') else
                        card_sounds.sound_wav(self.report, self.project, rep.get('id', sound)))
                import tempfile
                from . import audio_backend
                folder = tempfile.TemporaryDirectory(prefix='caelum_card_sound_')
                path = Path(folder.name) / 'sound.wav';path.write_bytes(data)
                player = audio_backend.create('caelum_card_sound')
                self.sound_play = (player, folder, sound)
                player.open(path);player.play()
            except Exception as error:
                self.stop_sound()
                messagebox.showerror('New Card', f'The sound could not be played: {error}', parent=self.window)
            finally:
                self.window.configure(cursor='')
        tree.bind('<Double-1>', lambda event: play() if tree.identify_row(event.y) else None)
        tools = ttk.Frame(f);tools.grid(row=2, column=0, columnspan=2, sticky='w')
        for text, command in (('Play / Stop', play), ('Use a WAV…', use_wav), ('Use Another Sound…', use_id), ('Silent', mute),
                              ('Keep the Same', keep)):
            ttk.Button(tools, text=text, command=command).pack(side='left', padx=(0, 6))
        self.sound_actions = {'play': play, 'wav': use_wav, 'id': use_id, 'mute': mute, 'keep': keep}   # tests

    def sounds_text(self):
        if not self.sounds:
            return "the base card's"
        return f'{len(self.sounds)} changed'

    def model_text(self):
        if self.is_story():
            look = f"; appearance of {self.story_look['name']}" if self.story_look else ''
            if self.story_model and self.story_model.get('disc'):
                return f"the unused NPC model {self.story_model['bml']} (drawn from the disc)" + look
            return (f"imported {self.story_model.get('title', 'model')} (a new file in the pack: {self.story_model['bml']})"
                    if self.story_model else "the base character's look") + look
        if not self.skin:
            return "the base card's"
        if self.skin.get('files'):
            return f"imported {self.skin.get('title', 'model')} (new files in the pack: {', '.join(self.skin['files'])})"
        if 'item' in self.skin:
            from . import card_models
            name = (card_models.catalog(self.report).get('names') or {}).get(self.skin['item'], (f"card {self.skin['item']}",))[0]
            return f"the item model of #{self.skin['item']:03d} {name} (copied into the pack)"
        return f"{self.skin['bml']} model {self.skin['model']}"

    def page_summary(self, f):
        try:
            card = self.card()
            text = (f"Card #{card['id']}: {card['name_en']} ({card['short_en']})\n"
                    f"From: #{card['base']} {cards.name(self.records[card['base']])}\n"
                    f"Stats: " + ', '.join(f"{k} {v}" for k, v in card['stats'].items()) + f", rarity {card['rarity']}\n"
                    f"Abilities: {self.abilities_text()}\n"
                    f"Text pages: {len(card['text']['E']) if 'E' in card.get('text', {}) else 'from the base card'}\n"
                    f"Picture: {self.picture.get() or 'placeholder'}\n"
                    + (f"Large Portrait: {self.large_picture.get() or 'placeholder'}\n"
                       f"Strip Icon: {self.strip_picture.get() or 'the base character' + chr(39) + 's'}\n"
                       f"Deck Image: {self.deck_picture.get() or 'made from the card picture'}\n"
                       f"Auto-unlock new character: {'on' if self.unlock.get() else 'off'}\n" if self.is_story() else '') +
                    f"Model: {self.model_text()}\n"
                    f"Sounds: {self.sounds_text()}\n\n"
                    'Finish adds it to the project (Undo removes it). Save the project and build the modpack to use it.')
        except FormatError as error:
            text = f'Not ready: {error}'
        ttk.Label(f, text=text, wraplength=640, justify='left').grid(row=0, column=0, sticky='w')

    def abilities_text(self):
        rows = self.ability_rows()
        if not rows:return 'none (the base card has none)'
        from . import i18n   # the words are translated here: the list is one value of the summary's text
        gone = set(self.dropped())
        return ', '.join(f"{name} ({i18n.tr('left out') if position in gone else i18n.tr('kept')})" for position, name, _, _ in rows)

    # ---- result
    def card(self):
        if self.base is None:raise FormatError('Choose a base card')
        stats = {}
        for key, var in self.stats.items():
            if not var.get().strip().isdigit():raise FormatError(f'{key.upper()} must be a number')
            stats[key] = int(var.get())
        card = {'id': int(self.number.get()), 'base': self.base, 'name_en': self.name_en.get().strip(),
                'short_en': (self.short_en.get().strip() or self.name_en.get().strip())[:self.size('short_en')].strip(), 'stats': stats,
                'rarity': int(self.rarity.get()) if self.rarity.get().strip().isdigit() else None}
        if self.name_jp.get().strip():card['name_jp'] = self.name_jp.get().strip()
        if self.short_jp.get().strip():card['short_jp'] = self.short_jp.get().strip()
        if self.dropped():card[new_cards.DROPPED] = self.dropped()
        if self.is_story():
            card['story'] = {'unlock': bool(self.unlock.get())}
            if self.story_look:card['story']['appearance'] = dict(self.story_look)
        if self.skin and not self.is_story():card['skin'] = dict(self.skin)
        if self.sounds and not self.is_story():card['sounds'] = [{'id': k, 'replace': {x: y for x, y in v.items() if x != 'title'}}
                                         for k, v in sorted(self.sounds.items())]
        if self.text_value is not None:
            card['text'] = {'E': [p.strip('\n') for p in self.text_value.split(f'\n{PAGE_BREAK}\n')]}
        new_cards.make_record(self.table, card)
        return card

    def done(self):
        self.save_step()
        try:
            card = self.card();pngs = None;large = strip = deck = None
            if self.is_story():
                from PIL import Image
                from . import card_art, story_chars
                if self.large_picture.get():
                    with Image.open(self.large_picture.get()) as picture:
                        large = card_art.new_story_large(card['id'], picture.convert('RGBA'))
                if self.strip_picture.get():
                    with Image.open(self.strip_picture.get()) as picture:
                        strip = picture.convert('RGBA')
                    story_chars.new_strip_member(self.project, card['id'])   # (refused here, before anything is stored)
                if self.deck_picture.get():
                    with Image.open(self.deck_picture.get()) as picture:
                        deck = picture.convert('RGBA')
                    story_chars.new_deck_member(self.project, card['id'])
                if self.story_model and self.story_model.get('disc'):
                    self.story_model = dict(self.story_model, card=card['id'])   # a disc model is only listed under the card
                elif self.story_model and self.story_model['card'] != card['id']:
                    raise FormatError('The card number changed after the model was imported: import the model again (Model page)')
            if self.picture.get():
                from PIL import Image
                from . import card_art
                with Image.open(self.picture.get()) as picture:
                    pngs = card_art.plan(self.report, self.project, card['id'], picture.convert('RGBA'))
                # The free numbers' art slots hold the placeholder other cards draw too: the pack gives this card its
                # own member files (card_art.own_member / pack_outputs), so they keep theirs.
            card = new_cards.add(self.project, card)
            if pngs:
                card_art.apply(self.project, pngs)
            if large:
                card_art.apply(self.project, large)
            if strip is not None:
                story_chars.strip_apply(self.project, card['id'], strip)
            if deck is not None:
                story_chars.deck_apply(self.project, card['id'], deck)
            if self.is_story() and self.story_model:
                story_chars.apply(self.project, self.story_model)
        except (FormatError, OSError) as error:
            messagebox.showerror('New Card', str(error), parent=self.window);return
        self.window.destroy()
        if self.on_done:self.on_done(card)
