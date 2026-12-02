"""Edit Jukebox window (Audio tab tool): the online lobby jukebox's price and the songs a modpack adds after its 52.

Each added song plays any track: a stock music stream or a track this project adds (New Music…). OK stores the price
and the song list in the project's music list caelum_music.txt (music_list.set_jukebox) as one Undo step. How Caelum
and the game use it: music_list."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from . import music_list
from .formats import FormatError

INTRO = ('The lobby jukebox plays one of its 52 songs for everyone in the lobby and charges each pick 100 Meseta. A '
         'modpack can change the price and add songs after the 52, each playing any stock track or a track this project '
         'adds (New Music…). Online, Caelum uses these settings only from a modpack the server provides (its mod '
         'list): a pack a player installed is switched off online, so the server decides the price. Players without '
         'the pack do not hear the added songs.')


class JukeboxWindow:
    def __init__(self, root, report, project, on_done=None):
        if project is None:
            raise FormatError('Open or create a project first: the jukebox settings are part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        music = music_list.load(project)
        self.songs = list(music['jukebox'])
        self.listed = music
        self.window = window = tk.Toplevel(root)
        window.title('Edit Jukebox')
        from . import uistate
        uistate.center(window, 900, 600, (760, 480));window.minsize(760, 480)
        window.columnconfigure(0, weight=1);window.rowconfigure(2, weight=1)
        ttk.Label(window, text=INTRO, wraplength=850, justify='left', padding=(12, 10, 12, 6)).grid(row=0, column=0, sticky='ew')
        top = ttk.Frame(window, padding=(12, 4));top.grid(row=1, column=0, sticky='ew')
        ttk.Label(top, text='Price per song (Meseta):').pack(side='left')
        self.price = tk.StringVar(value=str(music['price'] if music['price'] is not None else music_list.STOCK_PRICE))
        self.price_box = ttk.Spinbox(top, from_=0, to=music_list.PRICE_MAX, increment=10, textvariable=self.price, width=10)
        self.price_box.pack(side='left', padx=(6, 10))
        ttk.Label(top, foreground='#555', text='The game charges 100. The help window shows the new price.').pack(side='left')
        body = ttk.Frame(window, padding=(12, 4));body.grid(row=2, column=0, sticky='nsew')
        body.columnconfigure(0, weight=1);body.rowconfigure(1, weight=1)
        ttk.Label(body, text='Songs added after the 52 stock songs:').grid(row=0, column=0, sticky='w', pady=(0, 4))
        self.tree = ttk.Treeview(body, columns=('song', 'label', 'file'), show='headings', selectmode='browse', height=12)
        for key, text, width in (('song', 'Song', 60), ('label', 'Label in the menu', 320), ('file', 'Track', 260)):
            self.tree.heading(key, text=text);self.tree.column(key, width=width, stretch=key != 'song', anchor='w')
        bar = ttk.Scrollbar(body, orient='vertical', command=self.tree.yview);self.tree.configure(yscrollcommand=bar.set)
        self.tree.grid(row=1, column=0, sticky='nsew');bar.grid(row=1, column=1, sticky='ns')
        add_scrollbars(self.tree, vertical=bar)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.update_buttons())
        self.tree.bind('<Double-Button-1>', lambda e: self.edit_label())
        side = ttk.Frame(body, padding=(10, 0));side.grid(row=1, column=2, sticky='n')
        self.buttons = {}
        for label, command in (('Add Song…', self.add_song), ('Change Track…', self.change_track), ('Edit Label…', self.edit_label),
                               ('Remove', self.remove), ('Move Up', lambda: self.move(-1)), ('Move Down', lambda: self.move(1))):
            b = ttk.Button(side, text=label, command=command, width=16);b.pack(fill='x', pady=2)
            self.buttons[label] = b
        ttk.Label(window, foreground='#555', wraplength=850, justify='left', padding=(12, 4), text=(
            'An empty label shows the track\'s music label (New Music…) or its file name. Labels show in Latin letters '
            '(accents included) on European game languages and in Japanese on a Japanese game.')).grid(row=3, column=0, sticky='ew')
        bottom = ttk.Frame(window, padding=(12, 8));bottom.grid(row=4, column=0, sticky='ew')
        ttk.Button(bottom, text='Cancel', command=window.destroy).pack(side='right')
        ttk.Button(bottom, text='OK', command=self.ok).pack(side='right', padx=(0, 8))
        self.refresh()

    # ---- list
    def refresh(self, select=None):
        self.tree.delete(*self.tree.get_children())
        for k, (file, label) in enumerate(self.songs):
            shown = label or f'{music_list.song_label(self.listed, file, "")}  (default)'
            self.tree.insert('', 'end', iid=str(k), values=(music_list.STOCK_SONGS + 1 + k, shown, file))
        if select is not None and self.tree.exists(str(select)):
            self.tree.selection_set(str(select));self.tree.see(str(select))
        self.update_buttons()

    def chosen(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def update_buttons(self):
        k = self.chosen()
        from . import uistate
        for label in ('Change Track…', 'Edit Label…', 'Remove'):
            uistate.set_enabled(self.buttons[label], k is not None)
        uistate.set_enabled(self.buttons['Move Up'], k is not None and k > 0)
        uistate.set_enabled(self.buttons['Move Down'], k is not None and k < len(self.songs) - 1)
        uistate.set_enabled(self.buttons['Add Song…'], len(self.songs) < music_list.MAX_SONGS)

    # ---- actions
    def pick_track(self, current=None):
        """Modal list of every track a song can play; returns (file, suggested label) or None."""
        choices = music_list.choices(self.report, self.project)
        stock = {f.lower(): l for _, f, l in self.stock_songs()}
        window = tk.Toplevel(self.window)
        window.title('Choose Track')
        window.transient(self.window)
        ttk.Label(window, text='Track the song plays:').pack(anchor='w', padx=10, pady=(10, 4))
        frame = ttk.Frame(window);frame.pack(fill='both', expand=True, padx=10)
        box = tk.Listbox(frame, height=18, width=70, exportselection=False)
        bar = ttk.Scrollbar(frame, orient='vertical', command=box.yview);box.configure(yscrollcommand=bar.set)
        box.pack(side='left', fill='both', expand=True);bar.pack(side='right', fill='y')
        add_scrollbars(box, vertical=bar)
        for file, what in choices:
            note = stock.get(file.lower())
            box.insert('end', f'{file}   ({what}' + (f'; jukebox: {note}' if note and note != file else '') + ')')
        names = [f.lower() for f, _ in choices]
        if current and current.lower() in names:
            at = names.index(current.lower());box.selection_set(at);box.see(at)
        result = [None]
        def ok(_=None):
            sel = box.curselection()
            if sel:
                file, what = choices[sel[0]]
                label = stock.get(file.lower()) or (what.split(': ', 1)[1] if what.startswith('new music') else '')
                result[0] = (file, label)
            window.destroy()
        buttons = ttk.Frame(window);buttons.pack(fill='x', padx=10, pady=10)
        ttk.Button(buttons, text='OK', command=ok).pack(side='right')
        ttk.Button(buttons, text='Cancel', command=window.destroy).pack(side='right', padx=6)
        box.bind('<Double-Button-1>', ok)
        window.grab_set();self.window.wait_window(window)
        return result[0]

    def stock_songs(self):
        if not hasattr(self, '_stock'):
            try:self._stock = music_list.stock_songs(self.report, self.project)
            except Exception:self._stock = []
        return self._stock

    def ask_label(self, initial):
        label = simpledialog.askstring('Edit Jukebox', 'Label of the song in the jukebox menu (empty: the track\'s own label):',
                                       initialvalue=initial, parent=self.window)
        if label is None:
            return None
        label = label.strip()
        if label:
            try:music_list.check_label(label)
            except FormatError as error:
                messagebox.showerror('Edit Jukebox', str(error), parent=self.window);return None
        return label

    def add_song(self):
        picked = self.pick_track()
        if picked is None:
            return
        label = self.ask_label(picked[1])
        if label is None:
            return
        self.songs.append((picked[0], label))
        self.refresh(len(self.songs) - 1)

    def change_track(self):
        k = self.chosen()
        if k is None:
            return
        picked = self.pick_track(self.songs[k][0])
        if picked is not None:
            self.songs[k] = (picked[0], self.songs[k][1])
            self.refresh(k)

    def edit_label(self):
        k = self.chosen()
        if k is None:
            return
        label = self.ask_label(self.songs[k][1])
        if label is not None:
            self.songs[k] = (self.songs[k][0], label)
            self.refresh(k)

    def remove(self):
        k = self.chosen()
        if k is not None:
            del self.songs[k]
            self.refresh(min(k, len(self.songs) - 1) if self.songs else None)

    def move(self, delta):
        k = self.chosen()
        if k is None or not 0 <= k + delta < len(self.songs):
            return
        self.songs[k], self.songs[k + delta] = self.songs[k + delta], self.songs[k]
        self.refresh(k + delta)

    def price_value(self):
        text = self.price.get().strip()
        if not text.isdigit():
            raise FormatError(f'The price is a whole number of Meseta from 0 to {music_list.PRICE_MAX}')
        return music_list.check_price(int(text))

    def ok(self):
        try:
            music_list.set_jukebox(self.project, self.price_value(), self.songs)
        except FormatError as error:
            messagebox.showerror('Edit Jukebox', str(error), parent=self.window);return
        self.window.destroy()
        if self.on_done:
            self.on_done(True)
