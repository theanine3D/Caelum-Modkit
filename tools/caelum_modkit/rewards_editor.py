"""Rewards and Characters… window (Edit Map… on a download quest): the reward cards, the level overrides of the
post-battle drops and the Story Characters a player may not use (map_rewards.py); Apply stores them as one Undo step
in every language file of the quest (Project.edit_map_rewards)."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox

from . import chapter_descriptor as cd, map_rewards as mr, uistate
from .formats import FormatError


class RewardsEditor:
    def __init__(self, root, project, asset_id, changed):
        self.project, self.asset_id, self.changed = project, asset_id, changed
        project.map_language(asset_id)
        download = project.download_map(asset_id) is not None
        self.cards = mr.known_cards()
        self.labels = {card: f'{card:04X} · {name}' for card, name in sorted(self.cards.items())}
        self.by_label = {v: k for k, v in self.labels.items()}
        state = mr.parse(project.map_bytes(asset_id))
        self.window = w = tk.Toplevel(root)
        w.title('Map rewards and characters')
        uistate.center(w, 900, 640, (820, 560));w.transient(root);w.grab_set()
        body = ttk.Frame(w, padding=12);body.pack(fill='both', expand=True);body.columnconfigure(0, weight=1);body.columnconfigure(1, weight=1)
        ttk.Label(body, wraplength=860, justify='left', foreground='#555',
                  text='Reward cards are given when the player wins on this map (up to 16; the game skips Story Character, '
                       'boss attack / tech, rank D1-D3 and cannot-drop cards). The level overrides set the level the '
                       'post-battle drops use (-1: the player\'s own level). Unavailable Story Characters cannot lead the '
                       'player\'s deck here.' + (' Every language file of this quest gets the same values.' if download else
                                                    ' Only this language\'s map file changes (each language has its own).')).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 10))
        left = ttk.LabelFrame(body, text='Reward cards', padding=8);left.grid(row=1, column=0, sticky='nsew', padx=(0, 8))
        body.rowconfigure(1, weight=1);left.columnconfigure(0, weight=1);left.rowconfigure(0, weight=1)
        self.rewards = tk.Listbox(left, height=12, exportselection=False);self.rewards.grid(row=0, column=0, columnspan=3, sticky='nsew')
        add_scrollbars(self.rewards)
        for card in state['rewards']:self.rewards.insert('end', self.labels.get(card, f'{card:04X}'))
        self.pick = tk.StringVar()
        self.pick_box = ttk.Combobox(left, textvariable=self.pick, values=list(self.labels.values()), width=40)
        self.pick_box.grid(row=1, column=0, sticky='ew', pady=(6, 0))
        self.pick_box.bind('<KeyRelease>', lambda _: self.filter_cards())
        ttk.Button(left, text='Add', command=self.add_card).grid(row=1, column=1, padx=4, pady=(6, 0))
        ttk.Button(left, text='Remove', command=self.remove_card).grid(row=1, column=2, pady=(6, 0))
        levels = ttk.Frame(left);levels.grid(row=2, column=0, columnspan=3, sticky='w', pady=(10, 0))
        self.win = tk.StringVar(value=str(state['win_level'] if state['win_level'] >= 0 else -1))
        self.loss = tk.StringVar(value=str(state['loss_level'] if state['loss_level'] >= 0 else -1))
        ttk.Label(levels, text='Drop level after a win:').grid(row=0, column=0, sticky='w')
        ttk.Entry(levels, textvariable=self.win, width=6).grid(row=0, column=1, padx=6)
        ttk.Label(levels, text='after a loss:').grid(row=0, column=2, sticky='w')
        ttk.Entry(levels, textvariable=self.loss, width=6).grid(row=0, column=3, padx=6)
        right = ttk.LabelFrame(body, text='Unavailable Story Characters', padding=8);right.grid(row=1, column=1, sticky='nsew')
        self.blocked = [tk.BooleanVar(value=i in state['unavailable']) for i in range(cd.ALL)]
        for i in range(cd.ALL):
            ttk.Checkbutton(right, text=cd.character(i), variable=self.blocked[i]).grid(row=i % 21, column=i // 21, sticky='w', padx=(0, 16))
        buttons = ttk.Frame(w, padding=10);buttons.pack(fill='x')
        ttk.Button(buttons, text='Close', command=w.destroy).pack(side='right')
        ttk.Button(buttons, text='Apply', command=self.apply).pack(side='right', padx=6)

    def filter_cards(self):
        typed = self.pick.get().casefold()
        self.pick_box.configure(values=[v for v in self.labels.values() if typed in v.casefold()][:400])

    def add_card(self):
        label = self.pick.get()
        card = self.by_label.get(label)
        if card is None:
            try:card = int(label.split('·')[0].strip(), 16)
            except ValueError:card = None
        if card not in self.cards:
            messagebox.showinfo('Reward cards', 'Pick a card from the list (type part of its name or its hexadecimal number).', parent=self.window);return
        if self.rewards.size() >= mr.REWARD_COUNT:
            messagebox.showinfo('Reward cards', f'At most {mr.REWARD_COUNT} reward cards.', parent=self.window);return
        self.rewards.insert('end', self.labels[card])

    def remove_card(self):
        for index in reversed(self.rewards.curselection()):self.rewards.delete(index)

    def values(self):
        rewards = [self.by_label.get(label, None) for label in self.rewards.get(0, 'end')]
        if None in rewards:raise FormatError('Remove the reward entries that are not known cards')
        try:
            win, loss = int(self.win.get()), int(self.loss.get())
        except ValueError:
            raise FormatError('The drop levels are numbers (-1 = the player\'s level)')
        return {'rewards': rewards, 'unavailable': [i for i, var in enumerate(self.blocked) if var.get()],
                'win_level': win, 'loss_level': loss}

    def apply(self):
        try:
            self.project.edit_map_rewards(self.asset_id, **self.values())
        except FormatError as error:
            messagebox.showerror('Map rewards and characters', str(error), parent=self.window);return
        self.changed()
