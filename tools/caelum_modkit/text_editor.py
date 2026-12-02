"""Localized card-text pages with visible, validated formatting tokens.

The project's new cards (New Card…, new_cards) are listed at their ids ("(new card)"): their pages are the wizard's
text for this language, or the base card's pages with the new name when it has none. Apply Page stores the pages in
caelum_new_cards.json (new_cards.add: one Undo step; the 1024-byte record and the encoding are checked) and Restore
Card Text goes back to the base card's pages."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from tkinter import ttk, messagebox
from .table_sort import SortableTreeview
from . import card_text, uistate


def text_name(page):
    """The card name a first page shows: every line above its "-----" divider, joined (long names wrap, e.g.
    "Flowen's" / " Sword")."""
    lines = []
    for line in page.split("\n"):
        if line.lstrip().startswith("---") or line.startswith("\\t"):
            break
        lines.append(line.strip())
    return " ".join(l for l in lines if l) or page.split("\n", 1)[0]


class TextEditor:
    def __init__(self, root, project, asset_id, changed):
        self.project, self.asset_id, self.changed = project, asset_id, changed
        self.stock = project.text_baseline(asset_id)
        self.lang = card_text.language(project.report["assets"][asset_id])
        self.selected = None
        self.new_cards, self.new_pages = {}, {}   # new cards: id -> card / its pages (display text) for this language
        self.window = w = tk.Toplevel(root)
        w.title(f"Card text · {card_text.LANGUAGES[self.lang]}")
        w.geometry("1080x700");w.minsize(980, 650)
        w.transient(root);w.grab_set()
        w.columnconfigure(0, weight=1);w.columnconfigure(1, weight=2);w.rowconfigure(1, weight=1)
        top = ttk.Frame(w, padding=10);top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(top, text="Find ID/name:").pack(side="left")
        self.query = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.query, width=30);entry.pack(side="left", padx=5)
        entry.bind("<Return>", lambda _: self.refresh())
        for label, action in (("Filter", self.refresh), ("Undo", lambda: self.action(project.undo)),
                              ("Redo", lambda: self.action(project.redo)), ("Save Project", lambda: self.action(project.save))):
            ttk.Button(top, text=label, command=action).pack(side="left", padx=4)
        listing = ttk.Frame(w);listing.grid(row=1, column=0, sticky="nsew", padx=10)
        self.tree = SortableTreeview(listing, columns=("pages",), selectmode="browse")
        self.tree.heading("#0", text="ID · localized name");self.tree.column("#0", width=245)
        self.tree.heading("pages", text="Pages");self.tree.column("pages", width=50)
        scroll = ttk.Scrollbar(listing, command=self.tree.yview);scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set);self.tree.pack(fill="both", expand=True)
        add_scrollbars(self.tree, vertical=scroll)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        form = ttk.Frame(w, padding=10);form.grid(row=1, column=1, sticky="nsew")
        form.columnconfigure(0, weight=1);form.rowconfigure(3, weight=1)
        self.title = tk.StringVar(value="Select a card-text record")
        ttk.Label(form, textvariable=self.title).grid(row=0, column=0, sticky="w")
        self.page = ttk.Combobox(form, state="readonly", width=36)
        self.page.grid(row=1, column=0, sticky="w", pady=8)
        self.page.bind("<<ComboboxSelected>>", lambda _: self.load_page())
        ttk.Label(form, text="Formatting commands appear as \\tCG, \\tS, etc. Keep them and all line breaks.\n"
                  "Each text run must fit its stock byte budget. Literal backslash: \\\\.\n"
                  "Page 1 contains the localized name/header; later pages contain rules text.\n"
                  f"A line holds at most {card_text.limit_text(self.lang)}: longer lines run past the card.",
                  wraplength=600).grid(row=2, column=0, sticky="w", pady=6)
        self.text = tk.Text(form, wrap="none", undo=True, font=("Consolas", 11), width=44)
        self.text.grid(row=3, column=0, sticky="nsew")
        from . import text_preview   # the page as the game draws it, updated while typing
        form.columnconfigure(1, weight=1)
        self.preview = text_preview.Preview(form, line_reset=True);self.preview.grid(row=2, column=1, rowspan=2, sticky="nsew", padx=(8, 0))
        text_preview.attach(self.text, self.preview)
        from . import line_limit   # lines past the card's text box: red, typing stops there (card_text.line_limit)
        self.line_note = tk.StringVar()
        ttk.Label(form, textvariable=self.line_note, foreground="#a33").grid(row=6, column=0, sticky="w")
        line_limit.attach(self.text, lambda: self.lang, self.line_note,
                          allowed=lambda: card_text.stock_lines(self.stock, self.lang))
        horizontal = ttk.Scrollbar(form, orient="horizontal", command=self.text.xview)
        horizontal.grid(row=4, column=0, sticky="ew");self.text.configure(xscrollcommand=horizontal.set)
        buttons = ttk.Frame(form);buttons.grid(row=5, column=0, sticky="ew", pady=8)
        for title, action in (("Apply Page", self.apply), ("Restore Card Text", self.restore), ("Close", w.destroy)):
            ttk.Button(buttons, text=title, command=action).pack(side="left", padx=4)
        self.status = tk.StringVar()
        ttk.Label(w, textvariable=self.status, padding=10, wraplength=1000).grid(row=2, column=0, columnspan=2, sticky="w")
        self.refresh()
        stock_rows = card_text.records(self.stock)
        chosen = lambda: self.selected is not None
        uistate.track(w, {**uistate.project_rules(project),
                          "Apply Page": lambda: chosen() and self.page.current() >= 0,
                          "Restore Card Text": lambda: chosen() and (self.lang in (self.new_cards[self.selected].get("text") or {})
                                                                      if self.selected in self.new_cards else
                                                                      self.rows[self.selected-1][2] != stock_rows[self.selected-1][2])})

    def pages(self, ident):
        """The record's pages as display text (new cards: theirs)."""
        if ident in self.new_pages:
            return self.new_pages[ident]
        return [card_text.display(p, self.lang) for p in self.rows[ident-1][2]]

    def table_names(self):
        """{card id: name} from the project's card table (its name entry, not the text's first line, which can hold
        only part of a long name): English for the English text, Japanese for the Japanese one. The table holds no
        French, German or Spanish names: those lists keep the text's own name ({} here)."""
        if self.lang not in ("E", "J"):
            return {}
        try:
            from . import cards, new_cards
            table = self.project.card_bytes(new_cards.table_asset(self.project.report)["id"])
            key = "name_jp" if self.lang == "J" else "name_en"
            out = {}
            for record in cards.records(table):
                name = cards.names(record)[key].strip()
                if name:
                    out[int.from_bytes(record[:4], "big")] = name
            return out
        except Exception:   # no verified card table on this disc: the text's own names
            return {}

    def refresh(self):
        text = self.project.text_bytes(self.asset_id)
        self.rows = card_text.records(text)
        stock = card_text.records(self.stock)
        from . import new_cards
        from .formats import FormatError
        try:
            self.new_cards = {c["id"]: c for c in new_cards.load(self.project)}
        except FormatError:
            self.new_cards = {}
        self.new_pages = {}
        for ident, card in self.new_cards.items():
            shown = (card.get("text") or {}).get(self.lang)
            if shown is None:
                shown = new_cards.default_pages(text, self.lang, card["base"],
                                                card.get("name_jp" if self.lang == "J" else "name_en") or card.get("name_en", ""),
                                                card, new_cards.stock_table(self.project))
            self.new_pages[ident] = list(shown)
        table_names = self.table_names()
        selected, page = self.selected, self.page.current()
        self.tree.delete(*self.tree.get_children())
        query = self.query.get().casefold()
        for (ident, _, pages), (_, _, original) in zip(self.rows, stock):
            if ident in self.new_pages:
                shown = self.new_pages[ident]
                card = self.new_cards[ident]
                name = ((card.get("name_jp") if self.lang == "J" else None) or card.get("name_en")
                        or (text_name(shown[0]) if shown else "(no text)"))
                if query not in f"{ident} {name} new card custom".casefold():continue
                edited = self.lang in (self.new_cards[ident].get("text") or {})
                self.tree.insert("", "end", iid=str(ident), text=f"{ident} · {name} (new card)" + (" *" if edited else ""), values=(len(shown),))
                continue
            name = table_names.get(ident) or (text_name(card_text.display(pages[0], self.lang)) if pages else "(no text)")
            if query not in f"{ident} {name}".casefold():continue
            self.tree.insert("", "end", iid=str(ident), text=f"{ident} · {name}" + (" *" if pages != original else ""), values=(len(pages),))
        self.selected = None
        self.title.set("Select a card-text record");self.page.configure(values=())
        self.text.delete("1.0", "end")
        if selected is not None and self.tree.exists(str(selected)):
            self.tree.selection_set(str(selected));self.select()
            if 0 <= page < len(self.pages(selected)):self.page.current(page);self.load_page()
        if not any(row[2] for row in self.rows):
            self.status.set("This source has no translated pages for this language. Adding translations is not enabled.")
        else:
            self.status.set(f"{len(self.tree.get_children())} records · {'Unsaved project changes' if self.project.dirty else 'Project saved'} · Apply does not save. Text changes do not alter gameplay stats or abilities.")

    def select(self, _=None):
        selection = self.tree.selection()
        if not selection:return
        self.selected = int(selection[0])
        pages = self.pages(self.selected)
        self.title.set(f"Card-text ID {self.selected} · {card_text.LANGUAGES[self.lang]}" + (
            f" · new card (based on #{self.new_cards[self.selected]['base']})" if self.selected in self.new_cards else ""))
        self.page.configure(values=[f"{i+1} · {'Name / header' if i == 0 else 'Rules / continuation'}" for i in range(len(pages))])
        if pages:self.page.current(0)
        self.load_page()

    def load_page(self):
        self.text.delete("1.0", "end")
        page = self.page.current()
        if self.selected is not None and 0 <= page < len(self.pages(self.selected)):
            self.text.insert("1.0", self.pages(self.selected)[page])
        self.text.edit_reset()

    def action(self, callback):
        try:
            callback();self.changed();self.refresh()
        except Exception as error:
            messagebox.showerror("Cannot edit card text", str(error), parent=self.window)

    def new_card_text(self, pages):
        """Store a new card's pages for this language (None: back to the base card's pages)."""
        from . import new_cards
        card = dict(self.new_cards[self.selected])
        text = dict(card.get("text") or {})
        if pages is None:text.pop(self.lang, None)
        else:text[self.lang] = pages
        if text:card["text"] = text
        else:card.pop("text", None)
        new_cards.add(self.project, card)

    def apply(self):
        if self.selected is not None and self.page.current() >= 0:
            if self.selected in self.new_cards:
                pages = list(self.pages(self.selected));pages[self.page.current()] = self.text.get("1.0", "end-1c")
                self.action(lambda: self.new_card_text(pages))
                return
            self.action(lambda: self.project.edit_card_text(self.asset_id, self.selected, self.page.current(), self.text.get("1.0", "end-1c")))

    def restore(self):
        if self.selected is not None:
            if self.selected in self.new_cards:
                self.action(lambda: self.new_card_text(None))
                return
            self.action(lambda: self.project.restore_card_text(self.asset_id, self.selected))
