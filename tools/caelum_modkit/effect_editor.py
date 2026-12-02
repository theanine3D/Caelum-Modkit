"""The Card abilities window (Card Stats > Edit Abilities…): a card's existing ability slots, with stock abilities as
templates and bounded numeric magnitudes.

It works on a stock card (the project's card table, cards.update_effect) or one of the project's new cards
(caelum_new_cards.json, new_cards.edit_effect). It names each ability from the card's own text, shows the game's
description of it, and explains the magnitude in plain words (card_abilities)."""
import tkinter as tk
from tkinter import ttk, messagebox

from . import card_abilities, card_text, cards, uistate

LANG = "E"   # the names and descriptions shown come from the English card text


def english_text(project):
    """The project's English TextCard records (list), or [] when the disc has none."""
    asset = next((a for a in project.report["assets"] if a["kind"] == "Card text" and a.get("depth") == 0
                  and a["name"] == "TextCardE.bin"), None)
    if asset is None:
        return []
    try:
        return card_text.records(project.text_bytes(asset["id"]))
    except Exception:
        return []


class StockCard:
    """A card of the game's table."""
    def __init__(self, project, asset_id, card_id, text):
        self.project, self.asset_id, self.card_id = project, asset_id, card_id
        self.stock = project.card_baseline(asset_id)
        self.pages = next((list(rec[2]) for rec in text if rec[0] == card_id), [])
        self.note = ""

    def record(self):
        return next(r for r in cards.records(self.project.card_bytes(self.asset_id)) if int.from_bytes(r[:4], "big") == self.card_id)

    def restorable(self, index):
        stock = next(r for r in cards.records(self.stock) if int.from_bytes(r[:4], "big") == self.card_id)
        return cards.effect_slots(self.record())[index] != cards.effect_slots(stock)[index]

    def apply(self, index, template, expression):
        self.project.edit_card_effect(self.asset_id, self.card_id, index, template=template, expression=expression)

    def restore(self, index):
        self.project.restore_card_effect(self.asset_id, self.card_id, index)


class NewCard:
    """One of the project's new cards: its abilities start as its base card's; edits are kept in its JSON."""
    def __init__(self, project, asset_id, card_id, text):
        from . import new_cards
        self.new_cards, self.project, self.asset_id, self.card_id = new_cards, project, asset_id, card_id
        self.stock = project.card_baseline(asset_id)
        card = self.card()
        base = new_cards.records_by_id(new_cards.stock_table(project)).get(card["base"])
        shown = (card.get("text") or {}).get(LANG)
        if shown is None:   # the base card's pages until the new card has its own, less the abilities it leaves out
            shown = next((list(rec[2]) for rec in text if rec[0] == card["base"]), [])
            if base is not None:
                shown = new_cards.without_abilities(shown, LANG, base, new_cards.dropped_abilities(card, base))
        self.pages = list(shown)
        self.note = f"New card, made from #{card['base']} {cards.name(base) if base else ''}".rstrip()

    def card(self):
        return next(c for c in self.new_cards.load(self.project) if c["id"] == self.card_id)

    def record(self):
        return self.new_cards.make_record(self.new_cards.stock_table(self.project), self.card())

    def restorable(self, index):
        return self.new_cards.effect_edited(self.project, self.card(), index)

    def apply(self, index, template, expression):
        self.new_cards.edit_effect(self.project, self.card_id, index, template=template, expression=expression)

    def restore(self, index):
        self.new_cards.restore_effect(self.project, self.card_id, index)


class EffectEditor:
    def __init__(self, parent, project, asset_id, card_id, changed, new=False):
        self.project, self.asset_id, self.card_id, self.changed = project, asset_id, card_id, changed
        text = english_text(project)
        self.source = (NewCard if new else StockCard)(project, asset_id, card_id, text)
        self.stock = self.source.stock
        pages = {rec[0]: rec[2] for rec in text}
        self.users = card_abilities.effect_users(self.stock, text, LANG) if text else {}
        self.templates = cards.effect_templates(self.stock)
        stock_rows = {int.from_bytes(r[:4], "big"): r for r in cards.records(self.stock)}

        def template_label(ident, ordinal, name, slot):
            named = card_abilities.slot_names(stock_rows[ident], pages[ident][0], LANG) if pages.get(ident) else {}
            ability = named.get(ordinal) or card_abilities.effect_label(slot[1], self.users)
            return f"{ability} · from #{ident} {name} · magnitude {cards.magnitude(slot) or '(none)'}"
        self.choices = ["Keep this slot's current ability"] + [template_label(*t) for t in self.templates]

        self.window = window = tk.Toplevel(parent)
        window.title(f"Card abilities · {cards.name(self.source.record())} (#{card_id}) · Caelum Modkit")
        window.geometry("920x480")
        window.minsize(860, 440)
        window.transient(parent)
        window.grab_set()
        window.protocol("WM_DELETE_WINDOW", self.close)
        form = ttk.Frame(window, padding=14)
        form.pack(fill="both", expand=True)
        form.columnconfigure(1, weight=1)
        heading = f"{cards.name(self.source.record())} (#{card_id})" + (f" · {self.source.note}" if self.source.note else "")
        ttk.Label(form, text=heading, font=("TkDefaultFont", 11, "bold")).grid(row=0, column=0, columnspan=3, sticky="w")
        names = card_abilities.ability_names(self.source.pages[0], LANG) if self.source.pages else []
        self.listed = ttk.Label(form, text="Abilities on this card: " + (", ".join(names) if names else "none named in its card text"),
                                wraplength=860, justify="left")
        self.listed.grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 8))

        ttk.Label(form, text="Ability slot").grid(row=2, column=0, sticky="w", padx=(0, 10))
        self.slot = ttk.Combobox(form, state="readonly", width=60)
        self.slot.grid(row=2, column=1, sticky="w")
        self.slot.bind("<<ComboboxSelected>>", lambda _: self.refresh())
        self.description = tk.StringVar()
        ttk.Label(form, textvariable=self.description, wraplength=860, justify="left").grid(row=3, column=0, columnspan=3, sticky="w", pady=6)

        ttk.Label(form, text="Use the ability of").grid(row=4, column=0, sticky="w", padx=(0, 10))
        self.template = ttk.Combobox(form, state="readonly", values=self.choices)
        self.template.grid(row=4, column=1, columnspan=2, sticky="ew")
        self.template.current(0)
        self.template.bind("<<ComboboxSelected>>", lambda _: self.preview_template())
        self.details = tk.StringVar()
        ttk.Label(form, textvariable=self.details, wraplength=860, justify="left", foreground="#555").grid(row=5, column=0, columnspan=3, sticky="w", pady=6)

        ttk.Label(form, text="Magnitude").grid(row=6, column=0, sticky="w", padx=(0, 10), pady=(6, 0))
        line = ttk.Frame(form);line.grid(row=6, column=1, columnspan=2, sticky="w", pady=(6, 0))
        self.expression = tk.StringVar()
        ttk.Entry(line, textvariable=self.expression, width=22).pack(side="left")
        ttk.Button(line, text="What do the value names mean?", command=self.show_glossary).pack(side="left", padx=(10, 0))
        self.meaning = tk.StringVar()
        ttk.Label(form, textvariable=self.meaning, wraplength=860, justify="left").grid(row=7, column=0, columnspan=3, sticky="w", pady=(4, 6))
        self.expression.trace_add("write", lambda *_: self.meaning.set("Means: " + card_abilities.explain_magnitude(self.expression.get())))

        ttk.Label(form, text="The magnitude is how strong the ability is: the game works it out in battle from the values "
                  "it names. Keep the template's expression or type a whole number from -127 to 127.\n"
                  "Choosing another card's ability copies what it does: when it triggers, how long it lasts, its "
                  "condition and its target. The card's text is not changed: edit it with Card Text… so players see "
                  "the new ability. Only slots the card already uses can be edited.",
                  wraplength=860, justify="left").grid(row=8, column=0, columnspan=3, sticky="w", pady=10)
        buttons = ttk.Frame(form)
        buttons.grid(row=9, column=0, columnspan=3, sticky="ew", pady=8)
        for title, action in (("Apply Ability", self.apply), ("Restore Ability", self.restore),
                              ("Undo", lambda: self.action(project.undo)), ("Redo", lambda: self.action(project.redo)),
                              ("Close", self.close)):
            button = ttk.Button(buttons, text=title, command=action)
            button.pack(side="left", padx=(0, 7))
            if title == "Apply Ability":
                self.apply_button = button
        self.status = tk.StringVar()
        ttk.Label(form, textvariable=self.status, wraplength=860).grid(row=10, column=0, columnspan=3, sticky="w")
        self.restorable = False
        self.refresh(first=True)
        uistate.track(window, {"Undo": lambda: project.can_undo, "Redo": lambda: project.can_redo,
                               "Restore Ability": lambda: self.restorable})

    def close(self):
        parent = self.window.master
        self.window.destroy()
        if parent.winfo_exists():
            parent.grab_set()

    def slots(self):
        return cards.effect_slots(self.source.record())

    def slot_index(self):
        return max(self.slot.current(), 0)

    def current_slot(self):
        return self.slots()[self.slot_index()]

    def slot_labels(self):
        record = self.source.record()
        named = card_abilities.slot_names(record, self.source.pages[0], LANG) if self.source.pages else {}
        out = []
        for index, slot in enumerate(cards.effect_slots(record)):
            if not cards.active_effect(slot):
                out.append(f"Slot {index + 1} · empty")
            else:
                out.append(f"Slot {index + 1} · {named.get(index) or card_abilities.effect_label(slot[1], self.users)}")
        return out, named

    def describe(self, slot):
        text = lambda start, end: slot[start:end].split(b"\0", 1)[0].decode("ascii", "replace")
        self.details.set(f"What it does: {card_abilities.effect_label(slot[1], self.users)}. Technical details (set by "
                         f"the template): trigger 0x{slot[17]:02X}, duration {text(18, 22)!r}, condition "
                         f"{text(22, 26)!r}, target {text(26, 30)!r}, target mode {slot[30]}.")

    def refresh(self, first=False):
        labels, named = self.slot_labels()
        keep = self.slot_index() if not first else next((i for i, s in enumerate(self.slots()) if cards.active_effect(s)), 0)
        self.slot.configure(values=labels)
        self.slot.current(keep)
        slot = self.current_slot()
        active = cards.active_effect(slot)
        descriptions = card_abilities.ability_descriptions(self.source.pages, LANG) if self.source.pages else {}
        name = named.get(keep)
        if not active:
            self.description.set("This slot is empty: adding abilities is not enabled.")
        elif name:
            self.description.set(f"{name}: {descriptions.get(name) or 'the card text has no description of it.'}")
        elif descriptions:
            self.description.set("This card's abilities share its slots, so this slot is not named on its own. From the "
                                 "card text: " + " ".join(f"{n}: {d}" for n, d in descriptions.items()))
        else:
            self.description.set("The card text names no ability for this slot.")
        self.template.current(0)
        self.template.configure(state="readonly" if active else "disabled")
        self.apply_button.configure(state="normal" if active else "disabled")
        self.expression.set(cards.magnitude(slot))
        self.describe(slot)
        self.restorable = self.source.restorable(keep)
        self.status.set(("Unsaved project changes" if self.project.dirty else "Project saved") + " · Apply does not save."
                        if active else "")

    def preview_template(self):
        index = self.template.current()
        slot = self.templates[index-1][3] if index > 0 else self.current_slot()
        self.expression.set(cards.magnitude(slot))
        self.describe(slot)

    def show_glossary(self):
        top = tk.Toplevel(self.window)
        top.title("Magnitude value names · Caelum Modkit")
        top.transient(self.window)
        text = tk.Text(top, wrap="word", width=90, height=30)
        bar = ttk.Scrollbar(top, command=text.yview);text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y");text.pack(fill="both", expand=True)
        from .i18n import tr, tr_text   # the interface language (Language menu)
        text.insert("1.0", tr("A magnitude is a number, or value names and numbers joined by operators. The game reads "
                    "the values when the ability runs in battle.") + "\n\n" + tr_text(card_abilities.glossary()))
        text.configure(state="disabled")
        self.glossary_window = top

    def action(self, callback):
        try:
            callback()
            self.changed()
            self.refresh()
        except Exception as error:
            messagebox.showerror("Cannot edit ability", str(error), parent=self.window)

    def apply(self):
        def edit():
            index = self.template.current()
            template = self.templates[index-1][:2] if index > 0 else None
            self.source.apply(self.slot_index(), template, self.expression.get())
        self.action(edit)

    def restore(self):
        self.action(lambda: self.source.restore(self.slot_index()))
