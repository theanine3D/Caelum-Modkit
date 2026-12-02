"""Story Graph window: both campaigns as a row of chapter boxes (Hunters on top, Arkz below). Each box lists the
chapter's battle maps and what winning on them does; green arrows run from the map that advances the chapter to
the next chapter, red marks the story's ending. Select a chapter for its details (who offers each map, every
outcome with its cutscenes, game-wide flags its script uses) and open its descriptor or script."""
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from . import story_graph as sg

BOX_W, GAP, LINE, TOP = 190, 46, 16, 34
COLOURS = {1: '#1f8a4c', 2: '#b0243b', 3: '#2b5fb4', 0: '#666666'}


class StoryGraphWindow:
    def __init__(self, root, report, project, open_chapter=None, open_script=None):
        from .scene_import import Reader
        self.report, self.project, self.open_chapter, self.open_script = report, project, open_chapter, open_script
        self.graph = sg.build(report, Reader(report, project))
        self.window = window = tk.Toplevel(root)
        window.title('Story graph')
        from . import uistate
        uistate.center(window, 1320, 820, (900, 560));window.minsize(900, 560)
        hint = ttk.Label(window, foreground='#555', padding=(10, 8, 10, 6), justify='left', text=(
            'Each box is a chapter with its battle maps. Green = winning there moves to the next chapter (arrow), red = the story '
            'ends, blue = the battle chains into another map, grey = the chapter continues. Click a chapter for details; use the '
            'buttons to open its descriptor or script. Built from the chapter descriptors and English scripts' +
            (' of this project.' if project else ' on the disc.')))
        hint.pack(anchor='w', fill='x')
        window.bind('<Configure>', lambda e: hint.configure(wraplength=max(300, window.winfo_width() - 30)) if e.widget is window else None, add='+')
        pane = ttk.Panedwindow(window, orient='vertical');pane.pack(fill='both', expand=True, padx=10)
        top = ttk.Frame(pane);pane.add(top, weight=3)
        top.columnconfigure(0, weight=1);top.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(top, background='#fbfbf8', highlightthickness=0)
        xs = ttk.Scrollbar(top, orient='horizontal', command=self.canvas.xview);ys = ttk.Scrollbar(top, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
        self.canvas.grid(row=0, column=0, sticky='nsew');ys.grid(row=0, column=1, sticky='ns');xs.grid(row=1, column=0, sticky='ew')
        bottom = ttk.Frame(pane);pane.add(bottom, weight=2)
        bottom.columnconfigure(0, weight=1);bottom.rowconfigure(0, weight=1)
        self.details = tk.Text(bottom, height=12, wrap='word', font=('TkDefaultFont', 10));self.details.grid(row=0, column=0, sticky='nsew', pady=(6, 0))
        dscroll = ttk.Scrollbar(bottom, orient='vertical', command=self.details.yview);dscroll.grid(row=0, column=1, sticky='ns', pady=(6, 0))
        self.details.configure(yscrollcommand=dscroll.set, state='disabled')
        buttons = ttk.Frame(window, padding=10);buttons.pack(fill='x')
        self.chapter_button = ttk.Button(buttons, text='Open Chapter…', command=lambda: self.open('chapter'))
        self.script_button = ttk.Button(buttons, text='Open Script…', command=lambda: self.open('script'))
        self.chapter_button.pack(side='left');self.script_button.pack(side='left', padx=6)
        ttk.Button(buttons, text='Export Graphviz (.dot)…', command=self.export_dot).pack(side='left', padx=6)
        ttk.Button(buttons, text='Close', command=window.destroy).pack(side='right')
        self.selected = None;self.boxes = {}
        self.draw();self.show(None)

    # ---- drawing ----
    def box_lines(self, chapter):
        lines = []
        for m in chapter['maps']:
            outs = [o for o in chapter['outcomes'] if o['map'] == m['map']]
            result = max((o['result'] for o in outs), key=lambda r: (r == 1, r == 2, r == 3), default=0)
            tag = {1: 'NEXT', 2: 'END', 3: 'CHAIN', 0: ''}[result]
            if result == 3:
                target = next((o['chain_map'] for o in outs if o['result'] == 3 and o['chain_map'] is not None), None)
                tag = f'→ {target:03d}' if target is not None else 'CHAIN'
            episodes = sum(1 for o in outs if o['event_a'] or o['event_b'])
            lines.append((f'm000{m["map"]:03d}p  {tag}' + ('  ♪' * bool(episodes)), COLOURS.get(result, '#666')))
        return lines

    def draw(self):
        c = self.canvas;c.delete('all');self.boxes = {};self.anchor = {}
        y = 10
        for side, chapters in self.graph.items():
            c.create_text(10, y, text=side, anchor='nw', font=('TkDefaultFont', 11, 'bold'))
            lane_top = y + 22;tallest = 0
            for i, ch in enumerate(chapters):
                x = 10 + i * (BOX_W + GAP);lines = self.box_lines(ch)
                h = TOP + LINE * max(1, len(lines)) + 8;tallest = max(tallest, h)
                tag = f'ch_{side}_{ch["number"]}'
                rect = c.create_rectangle(x, lane_top, x + BOX_W, lane_top + h, fill='white', outline='#999', width=1, tags=(tag, 'box'))
                c.create_text(x + 8, lane_top + 6, text=f'Chapter {ch["number"]}', anchor='nw', font=('TkDefaultFont', 10, 'bold'), tags=(tag,))
                for k, (text, colour) in enumerate(lines):
                    ty = lane_top + TOP + k * LINE
                    c.create_text(x + 10, ty, text=text, anchor='nw', fill=colour, font=('Courier New', 9), tags=(tag,))
                    self.anchor[(side, ch['number'], k)] = (x + BOX_W, ty + LINE / 2)
                if ch['error']:c.create_text(x + 10, lane_top + TOP, text='(unreadable)', anchor='nw', fill='#b0243b', tags=(tag,))
                self.boxes[tag] = (rect, side, i)
                c.tag_bind(tag, '<Button-1>', lambda e, s=side, n=i: self.select(s, n))
            # arrows: advancing map → next chapter; ending marker
            for i, ch in enumerate(chapters):
                for k, m in enumerate(ch['maps']):
                    results = {o['result'] for o in ch['outcomes'] if o['map'] == m['map']}
                    sx, sy = self.anchor[(side, ch['number'], k)]
                    if 1 in results and i + 1 < len(chapters):
                        nx = 10 + (i + 1) * (BOX_W + GAP)
                        c.create_line(sx, sy, nx, lane_top + 14, arrow='last', fill=COLOURS[1], width=2)
                    if 2 in results:
                        c.create_text(sx + 6, sy, text='■ END', anchor='w', fill=COLOURS[2], font=('TkDefaultFont', 8, 'bold'))
            y = lane_top + tallest + 30
        c.configure(scrollregion=c.bbox('all'))

    # ---- selection ----
    def select(self, side, index):
        self.selected = (side, index)
        for tag, (rect, s, i) in self.boxes.items():
            self.canvas.itemconfigure(rect, outline='#1a4fa0' if (s, i) == self.selected else '#999', width=3 if (s, i) == self.selected else 1)
        self.show(self.graph[side][index])

    def show(self, chapter):
        self.details.configure(state='normal');self.details.delete('1.0', 'end')
        if chapter is None:
            text = ('Select a chapter. ' + ' · '.join(f'{side}: {len(ch)} chapters' for side, ch in self.graph.items()))
        else:
            text = '\n'.join(sg.describe(chapter))
        from .i18n import tr_text   # the interface language (Language menu)
        self.details.insert('1.0', tr_text(text));self.details.configure(state='disabled')
        for b in (self.chapter_button, self.script_button):b.state(['!disabled'] if chapter is not None else ['disabled'])

    def open(self, what):
        if self.selected is None:return
        chapter = self.graph[self.selected[0]][self.selected[1]]
        if what == 'chapter' and self.open_chapter:self.open_chapter(chapter['descriptor'])
        elif what == 'script' and self.open_script and chapter['script'] is not None:
            label = next((m['offered_by'][0] for m in chapter['maps'] if m['offered_by']), None)
            self.open_script(chapter['script'], label)

    def export_dot(self):
        path = filedialog.asksaveasfilename(parent=self.window, title='Export story graph', defaultextension='.dot', initialfile='story_graph.dot',
                                            filetypes=[('Graphviz', '*.dot')])
        if not path:return
        try:Path(path).write_text(sg.to_dot(self.graph), encoding='utf-8')
        except OSError as error:messagebox.showerror('Export', str(error), parent=self.window)
