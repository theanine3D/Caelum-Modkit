"""Card text editors: keep each line within the card's text box (card_text.line_limit) while typing.

The game breaks card text only at newlines, so a longer line runs past the card. attach() marks the part of a line
past the limit in red, stops typing that would make a line longer (pasting is checked by Apply / the wizard), and
writes a short note naming the long lines. Lines exactly as the stock file has them (`allowed`) are fine. Editors show
formatting codes as \\t... and a literal backslash as \\\\ (card_text.display); widths count what the game draws.
"""
from . import card_text

TAG = 'line_too_long'


def _width(line, lang):
    return card_text.display_line_width(line, lang)


def _visible_cut(line, lang, limit):
    """The column (index in the shown line) after which the line is past the limit, or None."""
    for end in range(len(line) + 1):
        if _width(line[:end], lang) > limit:
            return end - 1
    return None


def attach(text, lang, note, ignore=(), allowed=lambda: frozenset()):
    """text: tk.Text; lang: callable giving the language letter; note: tk.StringVar for the message; ignore: whole
    lines that are not card text (the wizard's page separator); allowed: callable giving stock lines (decoded)."""
    text.tag_configure(TAG, background='#f6c9c9', foreground='#900')

    def decoded(line):
        return line.replace('\\\\', '\0').replace('\\t', '\t').replace('\0', '\\')

    def update(_=None):
        if not text.winfo_exists():
            return
        text.tag_remove(TAG, '1.0', 'end')
        code = lang();limit = card_text.line_limit(code);stock = allowed() or frozenset()
        long = []
        for n, line in enumerate(text.get('1.0', 'end-1c').split('\n'), 1):
            if line in ignore or decoded(line) in stock:
                continue
            width = _width(line, code)
            if width > limit:
                cut = _visible_cut(line, code, limit)
                text.tag_add(TAG, f'{n}.{cut}', f'{n}.end')
                long.append(f'line {n} ({width})')
        note.set(f'Too long for the card (at most {card_text.limit_text(code)} per line): ' + ', '.join(long[:6])
                 + (' …' if len(long) > 6 else '') if long else '')

    def key(event):
        # a printable character typed (no selection to replace) into a line already at the limit: refused
        if not event.char or ord(event.char[0]) < 32 or event.state & 0x4 or text.tag_ranges('sel'):
            return None
        row, column = map(int, text.index('insert').split('.'))
        line = text.get(f'{row}.0', f'{row}.end')
        if line in ignore:
            return None
        after = line[:column] + event.char + line[column:]
        code = lang()
        if _width(after, code) > card_text.line_limit(code) and _width(after, code) > _width(line, code):
            text.bell()
            note.set(f'A line holds at most {card_text.limit_text(code)}; press Enter to start a new line.')
            return 'break'
        return None

    text.bind('<<Modified>>', update, add='+')
    text.bind('<KeyRelease>', update, add='+')
    text.bind('<KeyPress>', key, add='+')
    text.line_limit_key = key   # the typing check, for tests
    update()
    return update
