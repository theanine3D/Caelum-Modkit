"""Live preview of game text with its TAB codes applied, beside the card-text and UI-text editors.

The codes are read the way the game's font code reads them (port_TNECFontEORFunction_ParseEscapeCodes,
render/render_text.c, original 0x800A2068), on the editors' display form (TAB written as \\t, backslash as \\\\):
- TAB C + digit 0-9: text colour GAME_TEXT_COLOURS[digit] (u32[10] ARGB at 0x803EB3F8: black, blue, green, cyan, red,
  magenta, yellow, white, pink, light blue); TAB C G: the party-name colour (TNECFontEORFunction_GetPartyNameColor
  800A2308, 0xFFFFEA00 outside a party); TAB C a: the pool colour at r2-0x6DE8 (0xFFF5A052).
- TAB J / TAB E: a mode flag, nothing drawn.
- TAB + B S R I M F X O D u d l r: one special glyph (R ●, I ∞, M ♂, F ♀, X ×, O ○, D ・, u ↑, d ↓, l ←, r →; B and S are
  icons of the game font, 0xF065 / 0xF066, shown here as ◆ / ◇).
- Any other letter after TAB: drawn as text. The colour stays until the next colour code.
- Card text (line_reset): the card's text is drawn one line at a time, each line from the base colour (the card-text
  drawer in port/render/zz_modkit_cards.c splits at newline and calls PSO3_Font_DrawString per line), so a colour code
  lasts to the end of its line. Other text (Font_DrawText) keeps the colour across lines.
The preview is approximate: the game's font, line widths and wrapping are not reproduced.
"""
import tkinter as tk
from tkinter import ttk

COLOURS = ('#000000', '#0000FF', '#00FF00', '#00FFFF', '#FF0000', '#FF00FF', '#FFFF00', '#FFFFFF', '#FF8080', '#8080FF')
PARTY, POOL, DEFAULT = '#FFEA00', '#F5A052', '#FFFFFF'
GLYPHS = {'R': '●', 'I': '∞', 'M': '♂', 'F': '♀', 'X': '×', 'O': '○', 'D': '・', 'u': '↑', 'd': '↓', 'l': '←', 'r': '→',
          'B': '◆', 'S': '◇'}
ICONS = {'B', 'S'}
BACKGROUND = '#1c2442'


def raw_text(display):
    """The display form (\\t, \\\\) back to the text with real TABs; unknown escapes stay as they are."""
    out, i = [], 0
    while i < len(display):
        if display[i] == '\\' and i + 1 < len(display) and display[i + 1] in 't\\':
            out.append('\t' if display[i + 1] == 't' else '\\');i += 2
        else:
            out.append(display[i]);i += 1
    return ''.join(out)


def spans(display, colour=DEFAULT, line_reset=False):
    """[(text, colour, kind)] runs of a page as the game draws it: kind 'text', 'glyph' or 'icon'. line_reset: every
    line starts again from `colour` (card text)."""
    text = raw_text(display)
    base = colour
    out, i, run = [], 0, []
    def flush():
        if run:
            out.append((''.join(run), colour, 'text'));run.clear()
    while i < len(text):
        if text[i] == '\n' and line_reset:
            run.append('\n');flush();colour = base;i += 1
            continue
        if text[i] != '\t':
            run.append(text[i]);i += 1
            continue
        flush()
        while i < len(text) and text[i] == '\t':   # the escapes are consumed while the text points at a TAB
            i += 1
            if i >= len(text):
                break
            c = text[i]
            if not ('B' <= c <= 'u'):
                break                                # not a letter B..u: drawn as text
            if c in 'JE':
                i += 1;continue
            if c == 'C':
                i += 1
                k = text[i] if i < len(text) else ''
                if k == 'G':colour = PARTY;i += 1
                elif k == 'a':colour = POOL;i += 1
                elif k.isdigit():colour = COLOURS[int(k)];i += 1
                continue
            if c in GLYPHS:
                out.append((GLYPHS[c], colour, 'icon' if c in ICONS else 'glyph'));i += 1
                break
            break                                    # another letter: drawn as text
    flush()
    return out


class Preview(ttk.Frame):
    """A read-only, dark text box that shows a page with its codes applied."""
    def __init__(self, parent, title='Preview (approximate)', line_reset=False, **kw):
        super().__init__(parent, **kw)
        self.line_reset = line_reset   # card text: a colour code lasts to the end of its line
        self.title = ttk.Label(self, text=title, foreground='#444', justify='left')
        self.title.pack(anchor='w', fill='x')
        # the title wraps to the preview's width instead of being cut at the window edge
        self.bind('<Configure>', lambda e: self.title.configure(wraplength=max(120, e.width - 4)), add='+')
        self.text = tk.Text(self, wrap='word', background=BACKGROUND, foreground=DEFAULT, relief='flat', padx=8, pady=6,
                            font=('TkDefaultFont', 11), cursor='arrow', state='disabled', height=10, width=36)
        self.text.pack(fill='both', expand=True)
        self.title.configure(wraplength=self.text.winfo_reqwidth())   # until the first <Configure> gives the real width
        self.text.tag_configure('icon', foreground='#9aa6c8')
        self.tags = set()

    def show(self, display):
        t = self.text
        t.configure(state='normal');t.delete('1.0', 'end')
        for text, colour, kind in spans(display or '', line_reset=self.line_reset):
            tag = 'c' + colour[1:]
            if tag not in self.tags:
                t.tag_configure(tag, foreground=colour);self.tags.add(tag)
            t.insert('end', text, (tag, 'icon') if kind == 'icon' else (tag,))
        t.configure(state='disabled')


def attach(editor, preview):
    """Keep `preview` showing the tk.Text `editor`'s content, updated as it is typed (<<Modified>>)."""
    def update(_=None):
        if not editor.winfo_exists():
            return
        preview.show(editor.get('1.0', 'end-1c'))
        editor.edit_modified(False)
    editor.bind('<<Modified>>', update, add='+')
    update()
    return update
