"""Card rows of the Cards tab (mixed into gui.Modkit): the card's artwork in the 2D view (card_art.py) and editing
the selected card (Card Stats and Card Text open at it; card art export / import / restore covering every version:
big art (2x2 tiles), full art and thumbnail). Selecting a card row makes the card definition table the selection, so
the table's actions apply, with the card remembered in selected_card_row."""
from pathlib import Path
from tkinter import filedialog, messagebox


class CardsTab:
    selected_card_row = None
    selected_new_card = False   # the row is one of the project's new cards (Custom cards)
    card_art_ticket = 0

    def card_row(self):
        """The card id of the selected Cards-tab card row, else None."""
        return self.selected_card_row if self.category() == 'Cards' else None

    def card_definition_asset(self):
        return next((a['id'] for a in self.report['assets'] if a['kind'] == 'Card definitions' and a['depth'] > 0), None)

    def show_card_art(self, card):
        """Load the card's largest artwork (big art, else full art) in a worker and show its picture part in the 2D view."""
        from . import card_art
        self.card_art_ticket += 1;ticket = self.card_art_ticket
        self.texture_view.show_message('Loading the card artwork…')
        report, project = self.report, self.project
        def work():
            versions = [v for v in card_art.VERSIONS if card_art.has_version(report, card, v)]
            if not versions:raise ValueError('this card has no artwork slot')
            picture, numbers, edited = card_art.current_image(report, project, card, versions[0])
            return versions, picture, numbers, edited
        future = self.preview_pool.submit(work)
        def done():
            if ticket != self.card_art_ticket or self.card_row() != card:
                return
            if not future.done():
                self.root.after(40, done);return
            try:
                versions, picture, numbers, edited = future.result()
            except Exception as error:
                self.texture_view.show_message(f'No artwork: {error}');return
            shown = card_art.cropped(picture, versions[0])
            self.texture_view.show_image(shown, edited)
            where = (f'#{numbers[0]}-{numbers[-1]}' if len(numbers) > 1 else f'#{numbers[0]}')
            self.texture_view.note = (f'{card_art.LABEL[versions[0]]} ({"your replacement, " if edited else ""}{card_art.ARCHIVE} {where}) · '
                                      f'versions: {", ".join(card_art.LABEL[v] for v in versions)}')
            self.texture_view.draw()
        self.root.after(40, done)

    def edit_card_text_here(self):
        """Edit Card Text… for the selected card row: the TextCard file of a language, opened at the card."""
        card = self.card_row()
        if card is None or not self.project:
            return
        files = [a for a in self.report['assets'] if a['kind'] == 'Card text' and a['depth'] == 0]
        if not files:
            messagebox.showinfo('Card Text', 'This disc has no TextCard files.');return
        files.sort(key=lambda a: (not a['name'].lower().startswith('textcarde'), a['name'].lower()))   # English first
        def action():
            from .text_editor import TextEditor
            editor = TextEditor(self.root, self.project, files[0]['id'], lambda: (self.project_changed(), self.refresh()))
            if editor.tree.exists(str(card)):
                editor.tree.selection_set(str(card));editor.tree.see(str(card));editor.select()
        self.project_action(action, refresh=False)

    def export_card_art(self):
        """Export -> Card Art PNG…: every version as it would show (project edits included), cropped to the part the
        game draws (card_art.PICTURE; the black rest of the texture is left out): <name>.png (full art, 184x145),
        <name>_thumb.png (58x43) and <name>_big.png (512x400, from the four tiles) when it has one. A 2x / 4x
        replacement exports at its own scale. Import Card Art PNG takes these sizes back as they are."""
        card = self.card_row()
        if card is None:
            return
        from . import card_art
        kind = self.story_art_type(card, 'Export')
        if kind is None:
            return
        large, strip, deck = kind == 'large', kind == 'strip', kind == 'deck'
        path = filedialog.asksaveasfilename(title='Export the Strip Icon as PNG' if strip else 'Export the Large Portrait as PNG' if large
                                            else 'Export the Deck Image as PNG' if deck else 'Export card artwork as PNG', defaultextension='.png',
                                            initialfile=f'card_{card:03d}{"_strip" if strip else "_large" if large else "_deck" if deck else ""}.png',
                                            filetypes=[('PNG image', '*.png')])
        if not path:
            return
        report, project = self.report, self.project
        self.status.set(f'Exporting the artwork of card {card}…')
        def work():
            written = []
            if deck:    # a Story Character's Deck Image: the 131x93 face on its decks' tiles in the deck list
                from . import story_chars
                picture = story_chars.deck_image(report, project, card)
                picture.save(path)
                return [f'{Path(path).name} ({picture.width}x{picture.height})']
            if strip:   # a Story Character's Strip Icon: the 190x64 face strip of its deck editor row
                from . import story_chars
                picture = story_chars.strip_image(report, project, card)
                picture.save(path)
                return [f'{Path(path).name} ({picture.width}x{picture.height})']
            if large and card not in card_art.SC_LARGE:   # a new Story Character's: the project's own picture
                picture = card_art.new_story_large_image(project, card)
                from .formats import FormatError
                if picture is None:raise FormatError(f'Card {card} has no Large Portrait yet: import one first')
                picture.save(path)
                return [f'{Path(path).name} ({picture.width}x{picture.height})']
            if large:   # a Story Character's Large Portrait: one file, 512x512 (or its replacement's size), transparent
                picture, _, _ = card_art.current_image(report, project, card, card_art.LARGE)
                picture.save(path)
                return [f'{Path(path).name} ({picture.width}x{picture.height})']
            for version, suffix in ((card_art.FULL, ''), (card_art.THUMB, '_thumb'), (card_art.BIG, '_big')):
                if not card_art.has_version(report, card, version):continue
                picture, _, _ = card_art.current_image(report, project, card, version)
                picture = card_art.cropped(picture, version)
                target = Path(path).with_name(Path(path).stem + suffix + '.png');picture.save(target)
                written.append(f'{target.name} ({picture.width}x{picture.height})')
            return written
        future = self.preview_pool.submit(work)
        def done():
            if not future.done():
                self.root.after(50, done);return
            try:
                self.status.set('Exported ' + ', '.join(future.result()))
            except Exception as error:
                messagebox.showerror('Export card artwork', str(error))
        self.root.after(50, done)

    def card_art_edited(self):
        from . import card_art
        card = self.card_row()
        if card is None or not self.project:
            return False
        try:
            if card_art.edited_versions(self.project, card):
                return True
            from . import story_chars
            return story_chars.strip_edited(self.project, card) or story_chars.deck_edited(self.project, card)
        except Exception:
            return False

    def import_card_art(self):
        """Import -> Card Art PNG…: a new picture for every version of the selected card (big art, full art,
        thumbnail, each made from it). The sizes Export Card Art PNG writes (card_art.PICTURE) go in unstretched: the
        card's largest version (big art 512x400, else full art 184x145) makes every version, a smaller version's size
        only that version. A whole texture (512x512, 256x256, 64x64) replaces only that version. One Undo step;
        texture-pack PNGs in the pack."""
        card = self.card_row()
        if card is None or not self.project:
            return
        from . import card_art
        kind = self.story_art_type(card, 'Import')
        if kind is None:
            return
        if kind == 'large':
            return self.import_large_portrait(card)
        if kind == 'strip':
            return self.import_strip_icon(card)
        if kind == 'deck':
            return self.import_deck_image(card)
        try:
            available = card_art.versions(self.report, card)
        except Exception as error:
            messagebox.showerror('Replace card artwork', str(error));return
        top = available[0] if available else card_art.FULL
        tw, th = card_art.PICTURE[top]
        path = filedialog.askopenfilename(title=f'New artwork for card {card} ({card_art.LABEL[top]}: {tw}x{th}, as exported)',
                                          filetypes=[('Images', '*.png *.jpg *.jpeg'), ('PNG image', '*.png')])
        if not path:
            return
        try:
            from PIL import Image
            with Image.open(path) as source:
                picture = source.convert('RGBA')
            only = card_art.versions_for(picture.size, available)
            pngs = card_art.plan(self.report, self.project, card, picture, only)
            versions = sorted({card_art.version_of(m) for m in pngs}, key=card_art.ALL_VERSIONS.index)
            what = ' and '.join(card_art.LABEL[v] for v in versions)
            lines = [f'Replace the {what} of card {card}?', '']
            shown = ', '.join(f'{card_art.LABEL[v]} {card_art.PICTURE[v][0]}x{card_art.PICTURE[v][1]}' for v in available)
            if only:
                kind = ('texture' if picture.size[0] == picture.size[1] else 'shown part (as Export Card Art PNG writes it)')
                lines.append(f'Your PNG is {picture.width}x{picture.height}, the size of the {card_art.LABEL[only[0]]} {kind}, so only '
                             f'that version changes. Use the {card_art.LABEL[top]} size ({tw}x{th}) or any other size to replace every '
                             'version at once.')
            elif card_art.shown_version(picture.size) == top:
                lines.append(f'Your PNG is {picture.width}x{picture.height}, the {card_art.LABEL[top]} as Export Card Art PNG writes it: it '
                             'goes in unstretched, the unused black part of the texture is put back, and the other versions are made '
                             f'from it ({shown}).')
            else:
                lines.append(f'Each version is made from your picture, stretched to the part of the texture the game shows ({shown}).')
                if abs(picture.width / picture.height - tw / th) > 0.08:
                    lines.append(f'Note: your picture is {picture.width}x{picture.height}; the {card_art.LABEL[top]} is {tw}x{th}, so it is '
                                 'stretched.')
            others = sorted({c for v in versions for c in card_art.shared_cards(self.report, card, v)})
            if others:
                lines += ['', f'The game files hold the same picture for {len(others)} other card(s) (' + ', '.join(map(str, others[:12]))
                          + (' …' if len(others) > 12 else '') + '). They keep theirs: the pack gives this card its own copy '
                          '(needs Caelum from 2026-11-11 or newer).']
            lines += ['', 'The modpack carries it as texture replacements (any disc region); one Undo step.']
            if not messagebox.askyesno('Replace card artwork', '\n'.join(lines)):
                return
            card_art.apply(self.project, pngs)
        except Exception as error:
            messagebox.showerror('Replace card artwork', str(error));return
        self.project_changed();self.update_controls();self.show_card_art(card)
        self.status.set(f'Replaced the {what} of card {card}. Save the project and build the modpack.')

    STORY_ART_TYPES = (('card', 'Card Thumbnail', 'The picture on the card (and its small thumbnail).'),
                       ('large', 'Large Portrait', 'The full-body picture the deck editor shows for the selected character.'),
                       ('strip', 'Strip Icon', 'The face strip of the character\'s row in the deck editor list.'),
                       ('deck', 'Deck Image', 'The face on the tiles of the character\'s decks in the deck editor\'s deck list.'))

    def story_art_type(self, card, action):
        """Which artwork of a Story Character card to Export / Import: 'card' (Card Thumbnail), 'large' (Large Portrait)
        'strip' (Strip Icon) or None when cancelled. Asked in a small window, so a picture's size never decides what it
        is (a card picture may be 512x512 too; user 2026-11-20). Other cards: 'card', no window."""
        from . import card_art, story_chars
        if card not in card_art.SC_LARGE and not story_chars.is_new_story(self.project, card):   # (a new Story Character has the three too)
            return 'card'
        window = self.story_art_window(card, action)
        self.root.wait_window(window)
        return window.result

    def story_art_window(self, card, action):
        """The chooser window of story_art_type (its .result is set when it closes; .choice, .buttons for tests)."""
        import tkinter as tk
        from tkinter import ttk
        window = tk.Toplevel(self.root)
        window.title(f'{action} Story Character artwork')
        window.transient(self.root);window.resizable(False, False)
        window.result = None
        frame = ttk.Frame(window, padding=14);frame.pack(fill='both', expand=True)
        ttk.Label(frame, text=f'Which artwork of card {card} do you want to {action.lower()}?').pack(anchor='w', pady=(0, 8))
        window.choice = tk.StringVar(value='card');window.buttons = {}
        from . import story_chars
        new = story_chars.is_new_story(self.project, card)
        for key, label, note in self.STORY_ART_TYPES:
            if key == 'deck' and action == 'Import' and not new:
                continue   # only a new Story Character has a Deck Image of its own; the 24 stock ones keep the game's
            button = ttk.Radiobutton(frame, text=label, value=key, variable=window.choice)
            button.pack(anchor='w', pady=(4, 0))
            ttk.Label(frame, text=note, foreground='#555').pack(anchor='w', padx=(22, 0))
            window.buttons[key] = button
        row = ttk.Frame(frame);row.pack(anchor='e', pady=(14, 0))
        def accept():
            window.result = window.choice.get() if window.choice.get() in ('card', 'large', 'strip', 'deck') else None
            window.destroy()
        window.accept = accept
        ttk.Button(row, text=action, command=accept).pack(side='left', padx=(0, 8))
        ttk.Button(row, text='Cancel', command=window.destroy).pack(side='left')
        window.bind('<Return>', lambda _: accept());window.bind('<Escape>', lambda _: window.destroy())
        window.grab_set()
        return window

    def import_strip_icon(self, card):
        """Import -> Card Art PNG… -> Strip Icon: the face strip of a Story Character's row in the deck editor's list
        (story_chars.strip_apply: a 190x64 cell of the screen's layout package). Any size; resized to 190x64."""
        from . import story_chars
        w, h = story_chars.STRIP_SIZE
        path = filedialog.askopenfilename(title=f'New Strip Icon for card {card} ({w}x{h})',
                                          filetypes=[('Images', '*.png *.jpg *.jpeg'), ('PNG image', '*.png')])
        if not path:
            return
        try:
            from PIL import Image
            with Image.open(path) as source:
                picture = source.convert('RGBA')
            lines = [f'Replace the Strip Icon of card {card}?', '']
            if picture.size == (w, h):
                lines.append(f'Your picture is {w}x{h}: it goes in as it is.')
            else:
                lines.append(f'Your picture is {picture.width}x{picture.height}: it is resized to {w}x{h}.')
                if abs(picture.width / picture.height - w / h) > 0.25:
                    lines.append('Note: its shape is far from the strip\'s, so it will look stretched.')
            lines += ['', 'Only this character\'s strip changes: the picture in its row of the deck editor\'s character list. '
                          'The modpack carries it as a texture replacement; one Undo step.']
            if not messagebox.askyesno('Replace card artwork', '\n'.join(lines)):
                return
            done = []
            self.project_action(lambda: done.append(story_chars.strip_apply(self.project, card, picture)), refresh=False)
        except Exception as error:
            messagebox.showerror('Replace card artwork', str(error));return
        self.update_controls()
        self.status.set(f'Replaced the Strip Icon of card {card}. Save the project and build the modpack.' if done and done[0]
                        else f'The Strip Icon of card {card} already is that picture; nothing changed.')

    def import_deck_image(self, card):
        """Import -> Card Art PNG… -> Deck Image: the face on the tiles of a new Story Character's decks in the deck
        editor's deck list (story_chars.deck_apply). Any size; stretched to 131x93. Without one it is made from the
        card picture."""
        from . import story_chars
        w, h = story_chars.DECK_PICTURE
        path = filedialog.askopenfilename(title=f'New Deck Image for card {card} ({w}x{h})',
                                          filetypes=[('Images', '*.png *.jpg *.jpeg'), ('PNG image', '*.png')])
        if not path:
            return
        try:
            from PIL import Image
            with Image.open(path) as source:
                picture = source.convert('RGBA')
            lines = [f'Replace the Deck Image of card {card}?', '']
            if picture.size == (w, h):
                lines.append(f'Your picture is {w}x{h}: it goes in as it is.')
            else:
                lines.append(f'Your picture is {picture.width}x{picture.height}: it is resized to {w}x{h}.')
                if abs(picture.width / picture.height - w / h) > 0.25:
                    lines.append('Note: its shape is far from the tile picture\'s, so it will look stretched.')
            lines += ['', 'Only the picture on this character\'s deck tiles in the deck list changes. The modpack carries it '
                          'as a card texture of its own; one Undo step.']
            if not messagebox.askyesno('Replace card artwork', '\n'.join(lines)):
                return
            done = []
            self.project_action(lambda: done.append(story_chars.deck_apply(self.project, card, picture)), refresh=False)
        except Exception as error:
            messagebox.showerror('Replace card artwork', str(error));return
        self.update_controls()
        self.status.set(f'Replaced the Deck Image of card {card}. Save the project and build the modpack.' if done and done[0]
                        else f'The Deck Image of card {card} already is that picture; nothing changed.')

    def import_large_portrait(self, card):
        """Import -> Card Art PNG… -> Large Portrait: a Story Character's full-body picture of the deck editor
        (card_art.LARGE, four tiles). A picture of any size: 512x512 or 1024x1024 goes in as it is, anything else is
        stretched into the 512x512 square. The card picture is not touched. One Undo step."""
        from . import card_art
        path = filedialog.askopenfilename(title=f'New Large Portrait for card {card} (512x512, transparent background)',
                                          filetypes=[('Images', '*.png *.jpg *.jpeg'), ('PNG image', '*.png')])
        if not path:
            return
        try:
            from PIL import Image
            with Image.open(path) as source:
                picture = source.convert('RGBA')
            if card in card_art.SC_LARGE:
                pngs = card_art.plan(self.report, self.project, card, picture, [card_art.LARGE])
            else:   # a new Story Character: its own big-art slot (the pack ships the four tiles as member files)
                pngs = card_art.new_story_large(card, picture)
            lines = [f'Replace the Large Portrait of card {card}?', '']
            if picture.size in ((512, 512), (1024, 1024)):
                lines.append(f'Your picture is {picture.width}x{picture.height}: it goes in as it is.')
            else:
                lines.append(f'Your picture is {picture.width}x{picture.height}: it is stretched into the 512x512 square the game shows.')
                if abs(picture.width / picture.height - 1) > 0.08:
                    lines.append('Note: it is not square, so it will look stretched.')
            lines += ['', 'Only the Large Portrait changes; the card picture and its thumbnail stay. Keep the background transparent.',
                      '', 'The modpack carries it as texture replacements (any disc region); one Undo step.']
            if not messagebox.askyesno('Replace card artwork', '\n'.join(lines)):
                return
            card_art.apply(self.project, pngs)
        except Exception as error:
            messagebox.showerror('Replace card artwork', str(error));return
        self.project_changed();self.update_controls();self.show_card_art(card)
        self.status.set(f'Replaced the Large Portrait of card {card}. Save the project and build the modpack.')

    def restore_card_art(self):
        from . import card_art
        card = self.card_row()
        if card is None or not self.project:
            return
        from . import story_chars
        restored = []
        def action():   # one Undo step for the card pictures; the Strip Icon and Deck Image (a Story Character's) their own
            restored.append(card_art.restore(self.project, card))
            restored.append(story_chars.strip_restore(self.project, card))
            restored.append(story_chars.deck_restore(self.project, card))
        self.project_action(action, refresh=False)
        if any(restored):
            self.project_changed();self.update_controls();self.show_card_art(card)
            self.status.set(f'Card {card} shows its original artwork again, every version (Undo brings your picture back).')
