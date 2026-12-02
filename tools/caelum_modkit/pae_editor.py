"""UI Layout editor (Edit -> UI Layout… on a .pae file): the animated 2D screens of an AE package.

Pick a clip (a list of elements the game's code starts), scrub or play it in the preview, select an element in the
tree or by clicking it, and change its timing, size, flags, keyframe tracks and sprite; drag an element in the preview
to move it. Sprites (rectangles of the package's textures) are edited below the element or in the Sprites tab; a new
sprite is appended. Element and sprite numbers never change (the game's code starts clips and fills hooks by number),
so elements are not added or removed: hide one with its in/out times or its opacity. Apply stores the package in the
project as one Undo step (pae_anim.apply); Export… / Import… write and read the animation as JSON.
"""
import copy
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from . import pae_anim as pa
from .formats import FormatError
from .scroll_frame import add_scrollbars, scrolled

INTRO = ('The animated 2D screens of this package: menus, results and other screens are lists of elements (sprites, '
         'lists of elements, and hooks where the game puts text, cards or other content). Pick a clip, scrub or play '
         'it, select an element in the tree or click it in the preview, and change its timing, size, keyframes and '
         'sprite; drag it in the preview to move it. Numbers stay fixed because the game\'s code uses them, so elements '
         'are hidden (in/out times, opacity) rather than removed. Apply stores the package in the project.')
CANVAS = (800, 600)          # the picture the preview draws: the 640 x 480 screen with a margin around it
ORIGIN = (80, 60)
DEFAULTS = {'pivot': (0.0, 0.0), 'position': (0.0, 0.0), 'scale': (1.0, 1.0), 'rotation': (0.0,), 'opacity': (1.0,),
            'colour': (1.0, 1.0, 1.0)}


def _fmt(v):
    return f'{v:.4f}'.rstrip('0').rstrip('.') if isinstance(v, float) else str(v)


class PaeEditor:
    def __init__(self, root, report, project, asset_id, on_apply=None):
        self.report, self.project, self.asset_id, self.on_apply = report, project, asset_id, on_apply
        self.name = report['assets'][asset_id]['name']
        self.anim, _ = pa.load(report, project, asset_id)
        from .catalog import resolve
        self.disc_anim = pa.decode(pa.unpack(resolve(report, asset_id))['anim'])
        self.textures = pa.textures(report, project, asset_id)
        self.saved = copy.deepcopy(self.anim)
        self.history = []
        self.time = 0.0
        self.playing = False
        self.element = None;self.path = ();self.sprite = None;self.key = None;self.start = None;self.duration = 1.0
        self.rows = {};self.clip_starts = []
        self.photo = self.tex_photo = None
        self.window = window = tk.Toplevel(root)
        window.title(f'UI Layout: {self.name}')
        from . import uistate
        uistate.center(window, 1500, 900, (1150, 720));window.minsize(1150, 720)
        window.columnconfigure(0, weight=1);window.rowconfigure(2, weight=1)
        ttk.Label(window, text=INTRO, wraplength=1440, justify='left', padding=(12, 8, 12, 4)).grid(row=0, column=0, sticky='ew')
        self._top(window)
        self._body(window)
        self._bottom(window)
        window.bind('<Control-z>', lambda e: self.undo());window.bind('<Control-Z>', lambda e: self.undo())
        window.protocol('WM_DELETE_WINDOW', self.close)
        self.fill_clips()

    # ---- layout ----
    def _top(self, window):
        bar = ttk.Frame(window, padding=(12, 2));bar.grid(row=1, column=0, sticky='ew')
        ttk.Label(bar, text='Clip:').pack(side='left')
        self.clip = ttk.Combobox(bar, state='readonly', width=44)
        self.clip.pack(side='left', padx=(4, 6));self.clip.bind('<<ComboboxSelected>>', lambda e: self.pick_clip())
        self.every = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text='Every list', variable=self.every, command=self.fill_clips).pack(side='left', padx=(0, 14))
        ttk.Label(bar, text='Time:').pack(side='left')
        self.time_var = tk.DoubleVar(value=0.0)
        self.scale = ttk.Scale(bar, from_=0.0, to=1.0, variable=self.time_var, length=360, command=lambda v: self.scrub(float(v)))
        self.scale.pack(side='left', padx=4)
        self.time_label = ttk.Label(bar, text='0.00 s', width=9);self.time_label.pack(side='left')
        self.play_button = ttk.Button(bar, text='▶ Play', width=8, command=self.toggle_play);self.play_button.pack(side='left', padx=6)
        self.hooks = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='Show hook placeholders', variable=self.hooks, command=self.redraw).pack(side='left', padx=8)

    def _body(self, window):
        body = ttk.Panedwindow(window, orient='horizontal');body.grid(row=2, column=0, sticky='nsew', padx=12, pady=4)
        left = ttk.Notebook(body);body.add(left, weight=2)
        frame = ttk.Frame(left);left.add(frame, text='Elements')
        frame.columnconfigure(0, weight=1);frame.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(frame, columns=('what', 'time'), show='tree headings', selectmode='browse')
        self.tree.heading('#0', text='Element');self.tree.heading('what', text='Shows');self.tree.heading('time', text='In - out (s)')
        self.tree.column('#0', width=120);self.tree.column('what', width=170);self.tree.column('time', width=100)
        bar = ttk.Scrollbar(frame, orient='vertical', command=self.tree.yview);self.tree.configure(yscrollcommand=bar.set)
        self.tree.grid(row=0, column=0, sticky='nsew');bar.grid(row=0, column=1, sticky='ns');add_scrollbars(self.tree, vertical=bar)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.pick_element())
        frame = ttk.Frame(left);left.add(frame, text='Sprites')
        frame.columnconfigure(0, weight=1);frame.rowconfigure(0, weight=1)
        self.sprites = ttk.Treeview(frame, columns=('texture', 'rect', 'size'), show='headings', selectmode='browse')
        for c, t, w in (('texture', 'Texture', 130), ('rect', 'u, v, width, height', 150), ('size', 'Drawn size', 90)):
            self.sprites.heading(c, text=t);self.sprites.column(c, width=w)
        bar = ttk.Scrollbar(frame, orient='vertical', command=self.sprites.yview);self.sprites.configure(yscrollcommand=bar.set)
        self.sprites.grid(row=0, column=0, sticky='nsew');bar.grid(row=0, column=1, sticky='ns');add_scrollbars(self.sprites, vertical=bar)
        self.sprites.bind('<<TreeviewSelect>>', lambda e: self.pick_sprite())
        self.notebook = left
        middle = ttk.Frame(body);body.add(middle, weight=5)
        middle.columnconfigure(0, weight=1);middle.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(middle, background='#202030', highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        self.canvas.bind('<Configure>', lambda e: self.redraw())
        self.canvas.bind('<ButtonPress-1>', self.press);self.canvas.bind('<B1-Motion>', self.drag)
        self.canvas.bind('<ButtonRelease-1>', self.release)
        ttk.Label(middle, text='The dashed frame is the 640 x 480 screen. Click an element to select it; drag to move it '
                               '(every key of its position track moves).', foreground='#555').grid(row=1, column=0, sticky='w')
        outer, right = scrolled(body, width=470);body.add(outer, weight=0)   # the forms scroll when the window is low
        right.configure(padding=(8, 0));right.columnconfigure(0, weight=1)
        self._element_form(right)
        self._track_form(right)
        self._sprite_form(right)

    def _entry(self, parent, label, row, col=0, width=9):
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky='w', padx=(0, 4), pady=1)
        var = tk.StringVar()
        entry = ttk.Entry(parent, textvariable=var, width=width);entry.grid(row=row, column=col + 1, sticky='w', pady=1)
        return var, entry

    def _element_form(self, right):
        box = ttk.LabelFrame(right, text='Element', padding=6);box.grid(row=0, column=0, sticky='ew')
        self.element_title = ttk.Label(box, text='Select an element.', wraplength=420, justify='left')
        self.element_title.grid(row=0, column=0, columnspan=4, sticky='w', pady=(0, 4))
        self.fields = {}
        rows = (('ref', 'Sprite / list', 1, 0), ('flags', 'Draw flags', 1, 2), ('w', 'Width', 2, 0), ('h', 'Height', 2, 2),
                ('rate', 'Rate', 3, 0), ('start', 'Start (s)', 3, 2), ('in', 'In (s)', 4, 0), ('out', 'Out (s)', 4, 2))
        for key, label, r, c in rows:
            var, entry = self._entry(box, label, r, c)
            entry.bind('<Return>', lambda e: self.commit_element());entry.bind('<FocusOut>', lambda e: self.commit_element())
            self.fields[key] = (var, entry)
        ttk.Label(box, foreground='#555', wraplength=420, justify='left',
                  text='Draw flags: 4 = additive blending. The element shows while in <= its time < out; its time is '
                       '(clip time - start / rate) x rate. Width and height set the pivot (their half).').grid(
            row=5, column=0, columnspan=4, sticky='w', pady=(4, 0))

    def _track_form(self, right):
        box = ttk.LabelFrame(right, text='Keyframe tracks', padding=6);box.grid(row=1, column=0, sticky='ew', pady=6)
        box.columnconfigure(1, weight=1)
        ttk.Label(box, text='Track:').grid(row=0, column=0, sticky='w')
        self.track = ttk.Combobox(box, state='readonly', width=30);self.track.grid(row=0, column=1, sticky='w')
        self.track.bind('<<ComboboxSelected>>', lambda e: self.fill_keys())
        self.keys = ttk.Treeview(box, columns=('time', 'values'), show='headings', height=6, selectmode='browse')
        self.keys.heading('time', text='Time (s)');self.keys.heading('values', text='Values')
        self.keys.column('time', width=70);self.keys.column('values', width=330)
        self.keys.grid(row=1, column=0, columnspan=2, sticky='ew', pady=4)
        self.keys.bind('<<TreeviewSelect>>', lambda e: self.pick_key())
        line = ttk.Frame(box);line.grid(row=2, column=0, columnspan=2, sticky='ew')
        ttk.Label(line, text='Time').pack(side='left')
        self.key_time = tk.StringVar();ttk.Entry(line, textvariable=self.key_time, width=8).pack(side='left', padx=4)
        ttk.Label(line, text='Values').pack(side='left')
        self.key_values = tk.StringVar();ttk.Entry(line, textvariable=self.key_values, width=34).pack(side='left', padx=4)
        buttons = ttk.Frame(box);buttons.grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))
        for n, (text, command) in enumerate((('Add Key Here', self.add_key), ('Set Key', self.set_key),
                                             ('Delete Key', self.delete_key), ('Remove Track', self.remove_track))):
            ttk.Button(buttons, text=text, command=command).grid(row=n // 2, column=n % 2, sticky='ew', padx=(0, 4), pady=1)
        ttk.Label(box, foreground='#555', wraplength=420, justify='left',
                  text='Values are separated by commas: pivot, position and scale x, y; rotation in degrees; opacity '
                       '0-1; colour r, g, b (0-1); corners x, y of the four corners. Add Key Here adds a key at the '
                       'element\'s current time with its current values (or the track\'s defaults).').grid(
            row=4, column=0, columnspan=2, sticky='w', pady=(4, 0))

    def _sprite_form(self, right):
        box = ttk.LabelFrame(right, text='Sprite', padding=6);box.grid(row=2, column=0, sticky='ew')
        self.sprite_title = ttk.Label(box, text='Select a sprite element or a sprite.');self.sprite_title.grid(row=0, column=0, columnspan=4, sticky='w')
        ttk.Label(box, text='Texture').grid(row=1, column=0, sticky='w')
        self.texture = ttk.Combobox(box, state='readonly', width=24, values=[f'{i}: {n}' for i, (n, _) in enumerate(self.textures)])
        self.texture.grid(row=1, column=1, columnspan=3, sticky='w');self.texture.bind('<<ComboboxSelected>>', lambda e: self.commit_sprite())
        self.sfields = {}
        for key, label, r, c in (('u', 'u', 2, 0), ('v', 'v', 2, 2), ('du', 'Width (texels)', 3, 0), ('dv', 'Height (texels)', 3, 2),
                                 ('w', 'Drawn width', 4, 0), ('h', 'Drawn height', 4, 2), ('flags', 'Flags', 5, 0)):
            var, entry = self._entry(box, label, r, c, width=7)
            entry.bind('<Return>', lambda e: self.commit_sprite());entry.bind('<FocusOut>', lambda e: self.commit_sprite())
            self.sfields[key] = (var, entry)
        buttons = ttk.Frame(box);buttons.grid(row=6, column=0, columnspan=4, sticky='w', pady=4)
        ttk.Button(buttons, text='New Sprite (Copy)', command=self.copy_sprite).pack(side='left')
        self.tex_canvas = tk.Canvas(box, width=200, height=200, background='#303040', highlightthickness=0)
        self.tex_canvas.grid(row=7, column=0, columnspan=4, sticky='w')
        ttk.Label(box, foreground='#555', wraplength=420, justify='left',
                  text='u, v, width and height pick the rectangle of the texture in texels of a 256-wide texture (the '
                       'game divides them by 256); the drawn size is the quad on the screen. New Sprite (Copy) appends a '
                       'copy for the selected element, so its rectangle can change without changing other elements.').grid(
            row=8, column=0, columnspan=4, sticky='w')

    def _bottom(self, window):
        bar = ttk.Frame(window, padding=(12, 4, 12, 10));bar.grid(row=3, column=0, sticky='ew')
        for text, command in (('Export…', self.export), ('Import…', self.import_json), ('Disc Version', self.disc_version),
                              ('Undo', self.undo)):
            ttk.Button(bar, text=text, command=command).pack(side='left', padx=(0, 6))
        ttk.Button(bar, text='Close', command=self.close).pack(side='right')
        ttk.Button(bar, text='Apply', command=self.apply).pack(side='right', padx=6)
        self.status = ttk.Label(bar, text='', foreground='#444');self.status.pack(side='left', padx=12)
        self.pending = ttk.Label(bar, text='', foreground='#a05000');self.pending.pack(side='left')

    # ---- clips and the trees ----
    def fill_clips(self):
        starts = pa.lists(self.anim) if self.every.get() else pa.roots(self.anim)
        self.clip_starts = starts
        labels = []
        for s in starts:
            n = sum(1 for _ in pa.walk(self.anim, s))
            labels.append(f'Clip #{s}: {n} element(s), {pa.duration(self.anim, s):.2f} s')
        from .i18n import tr   # (combobox values do not pass the Tk translation layer)
        self.clip.configure(values=[tr(label) for label in labels])
        if starts:
            keep = getattr(self, 'start', None)
            self.clip.current(starts.index(keep) if keep in starts else 0)
        self.pick_clip()

    def pick_clip(self):
        if not self.clip_starts:
            self.start = None;self.tree.delete(*self.tree.get_children());self.redraw();return
        self.start = self.clip_starts[max(0, self.clip.current())]
        self.duration = max(pa.duration(self.anim, self.start), 0.1)
        self.scale.configure(to=self.duration)
        self.time = min(self.time, self.duration);self.time_var.set(self.time)
        self.fill_tree();self.fill_sprites();self.redraw()

    def element_text(self, i):
        e = self.anim['elements'][i]
        if e['type'] == 2:
            return f'list #{e["ref"]}'
        s = self.anim['sprites'][e['ref']]
        name = self.textures[s['texture']][0] if s['texture'] < len(self.textures) else f'texture {s["texture"]}'
        return ('hook, ' if e['type'] == 3 else '') + f'sprite {e["ref"]} ({name})'

    def fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        parents = {(): ''}
        for n, (i, path) in enumerate(pa.walk(self.anim, self.start)):
            e = self.anim['elements'][i]
            iid = f'r{n}'
            self.rows[iid] = (i, path)
            kind = pa.TYPES[e['type']]
            self.tree.insert(parents.get(path, ''), 'end', iid=iid, text=f'#{i} {kind}', open=len(path) < 1,
                             values=(self.element_text(i), f'{_fmt(e["in"])} - {_fmt(e["out"])}' if e['out'] < 1e6 else f'{_fmt(e["in"])} -'))
            if e['type'] == 2:
                parents[path + (i,)] = iid

    def fill_sprites(self):
        self.sprites.delete(*self.sprites.get_children())
        for i, s in enumerate(self.anim['sprites']):
            name = self.textures[s['texture']][0] if s['texture'] < len(self.textures) else str(s['texture'])
            self.sprites.insert('', 'end', iid=f's{i}', text=str(i),
                                values=(f'{i}: {name}', ', '.join(map(str, s['uv'])), f'{s["size"][0]} x {s["size"][1]}'))

    def refresh_row(self):
        for iid, (i, path) in self.rows.items():
            if i == self.element:
                e = self.anim['elements'][i]
                self.tree.item(iid, values=(self.element_text(i), f'{_fmt(e["in"])} - {_fmt(e["out"])}' if e['out'] < 1e6 else f'{_fmt(e["in"])} -'))

    # ---- selection ----
    def pick_element(self):
        sel = self.tree.selection()
        if not sel or sel[0] not in self.rows:return
        self.element, self.path = self.rows[sel[0]]
        e = self.anim['elements'][self.element]
        self.sprite = e['ref'] if e['type'] != 2 else None
        self.fill_element();self.fill_tracks();self.fill_sprite();self.redraw()

    def pick_sprite(self):
        sel = self.sprites.selection()
        if not sel:return
        self.sprite = int(sel[0][1:])
        self.fill_sprite()

    def fill_element(self):
        e = self.anim['elements'][self.element]
        kind = {1: 'a sprite', 2: 'a list of elements', 3: 'a hook: the game\'s code puts content here (the preview '
                'shows its placeholder sprite)'}[e['type']]
        self.element_title.configure(text=f'Element #{self.element}: {kind}.')
        values = {'ref': e['ref'], 'flags': e['flags'], 'w': e['size'][0], 'h': e['size'][1], 'rate': e['rate'],
                  'start': e['start'], 'in': e['in'], 'out': e['out']}
        for key, (var, _) in self.fields.items():var.set(_fmt(values[key]))

    def fill_tracks(self):
        e = self.anim['elements'][self.element]
        values = [f'{s} ({len(e["tracks"][s])} keys)' if s in e['tracks'] else f'{s} (none)' for s in pa.SLOTS]
        from .i18n import tr
        self.track.configure(values=[tr(v) for v in values])
        if self.track.current() < 0:
            self.track.current(next((k for k, s in enumerate(pa.SLOTS) if s in e['tracks']), 1))
        else:
            self.track.current(self.track.current())
        self.fill_keys()

    def slot(self):
        return pa.SLOTS[max(0, self.track.current())]

    def fill_keys(self):
        self.keys.delete(*self.keys.get_children())
        if self.element is None:return
        keys = self.anim['elements'][self.element]['tracks'].get(self.slot(), [])
        for n, (time, values) in enumerate(keys):
            self.keys.insert('', 'end', iid=f'k{n}', values=(_fmt(time), ', '.join(_fmt(v) for v in values)))
        self.key = None;self.key_time.set(_fmt(round(self.local_time(), 4)));self.key_values.set('')

    def pick_key(self):
        sel = self.keys.selection()
        if not sel:return
        self.key = int(sel[0][1:])
        time, values = self.anim['elements'][self.element]['tracks'][self.slot()][self.key]
        self.key_time.set(_fmt(time));self.key_values.set(', '.join(_fmt(v) for v in values))
        self.scrub_to_local(time)

    def fill_sprite(self):
        if self.sprite is None or not 0 <= self.sprite < len(self.anim['sprites']):
            self.sprite_title.configure(text='Select a sprite element or a sprite.');self.tex_canvas.delete('all');return
        s = self.anim['sprites'][self.sprite]
        users = sum(1 for e in self.anim['elements'] if e and e['type'] != 2 and e['ref'] == self.sprite)
        self.sprite_title.configure(text=f'Sprite {self.sprite}: used by {users} element(s).')
        if s['texture'] < len(self.textures):self.texture.current(s['texture'])
        values = dict(zip(('u', 'v', 'du', 'dv'), s['uv']));values.update(w=s['size'][0], h=s['size'][1], flags=s['flags'])
        for key, (var, _) in self.sfields.items():var.set(str(values[key]))
        self.draw_texture()

    def draw_texture(self):
        from PIL import ImageTk
        s = self.anim['sprites'][self.sprite]
        self.tex_canvas.delete('all')
        if s['texture'] >= len(self.textures):return
        picture = self.textures[s['texture']][1]
        k = 200 / max(picture.size)
        shown = picture.resize((max(1, int(picture.width * k)), max(1, int(picture.height * k))))
        self.tex_photo = ImageTk.PhotoImage(shown)
        self.tex_canvas.create_image(0, 0, anchor='nw', image=self.tex_photo)
        u, v, du, dv = s['uv']
        fx, fy = picture.width / 256 * k, picture.height / 256 * k
        self.tex_canvas.create_rectangle(u * fx, v * fy, (u + du) * fx, (v + dv) * fy, outline='#ffcc00')

    # ---- time ----
    def scrub(self, value):
        self.time = value;self.time_label.configure(text=f'{value:.2f} s')
        if self.element is not None and self.key is None:self.key_time.set(_fmt(round(self.local_time(), 4)))
        self.redraw()

    def local_time(self):
        if self.element is None:return self.time
        _, t = pa.context(self.anim, self.path, self.time)
        return pa.local_time(self.anim['elements'][self.element], t)

    def scrub_to_local(self, local):
        """Move the clip time so the element's own time is `local` (its list's times inverted)."""
        t = local
        for i in reversed(self.path + (self.element,)):
            e = self.anim['elements'][i];t = t / e['rate'] + e['start'] / e['rate']
        t = max(0.0, min(self.duration, t));self.time_var.set(t);self.scrub(t)

    def toggle_play(self):
        self.playing = not self.playing
        self.play_button.configure(text='⏸ Pause' if self.playing else '▶ Play')
        if self.playing:self.tick()

    def tick(self):
        if not self.playing or not self.window.winfo_exists():return
        import time
        began = time.perf_counter()
        t = self.time + 1 / 30
        if t > self.duration:t = 0.0
        self.time_var.set(t);self.scrub(t)
        spent = int((time.perf_counter() - began) * 1000)
        self.window.after(max(10, 33 - spent), self.tick)

    # ---- the preview ----
    def redraw(self):
        from PIL import Image, ImageDraw, ImageTk
        width, height = max(self.canvas.winfo_width(), 50), max(self.canvas.winfo_height(), 50)
        self.canvas.delete('all')
        if self.start is None:
            self.canvas.create_text(width // 2, height // 2, text='This package has no element lists.', fill='white');return
        try:
            picture = pa.render(self.anim, [t for _, t in self.textures], self.start, self.time, CANVAS, ORIGIN,
                                hooks=self.hooks.get(), background=(32, 32, 48, 255), highlight=self.element)
        except Exception as error:
            self.canvas.create_text(width // 2, height // 2, text=f'Preview failed: {error}', fill='white');return
        draw = ImageDraw.Draw(picture)
        x0, y0 = ORIGIN
        for k in range(0, 640, 16):
            draw.line([(x0 + k, y0), (x0 + k + 8, y0)], fill=(160, 160, 180, 255));draw.line([(x0 + k, y0 + 480), (x0 + k + 8, y0 + 480)], fill=(160, 160, 180, 255))
        for k in range(0, 480, 16):
            draw.line([(x0, y0 + k), (x0, y0 + k + 8)], fill=(160, 160, 180, 255));draw.line([(x0 + 640, y0 + k), (x0 + 640, y0 + k + 8)], fill=(160, 160, 180, 255))
        self.view_scale = min(width / CANVAS[0], height / CANVAS[1])
        shown = picture.resize((max(1, int(CANVAS[0] * self.view_scale)), max(1, int(CANVAS[1] * self.view_scale))), Image.BILINEAR)
        self.photo = ImageTk.PhotoImage(shown)
        self.canvas.create_image(0, 0, anchor='nw', image=self.photo)

    def to_screen(self, event):
        k = getattr(self, 'view_scale', 1.0) or 1.0
        return event.x / k - ORIGIN[0], event.y / k - ORIGIN[1]

    def press(self, event):
        self.drag_from = None
        x, y = self.to_screen(event)
        quads = pa.draw_list(self.anim, self.start, self.time, hooks=self.hooks.get()) if self.start is not None else []
        hit = None
        for q in reversed(quads):   # drawn last = on top
            if _inside(q['corners'], x, y):
                hit = q;break
        if hit is None:return
        index = hit['element']
        if self.element is not None and self.element in hit['path']:
            index = self.element   # a list element stays selected: drag moves the whole list
        row = next((iid for iid, (i, p) in self.rows.items() if i == index and p == tuple(hit['path'][:hit['path'].index(index)])), None)
        if row is not None and (not self.tree.selection() or self.tree.selection()[0] != row):
            self.tree.selection_set(row);self.tree.see(row);self.pick_element()
        self.drag_from = (x, y);self.drag_saved = False

    def drag(self, event):
        if not getattr(self, 'drag_from', None) or self.element is None:return
        x, y = self.to_screen(event)
        dx, dy = x - self.drag_from[0], y - self.drag_from[1]
        if abs(dx) + abs(dy) < 1:return
        if not self.drag_saved:
            self.remember();self.drag_saved = True
        try:
            pa.move(self.anim, self.element, dx, dy, self.path, self.time)
        except FormatError as error:
            self.status.configure(text=str(error));return
        self.drag_from = (x, y)
        self.fill_tracks();self.redraw()

    def release(self, event):
        if getattr(self, 'drag_saved', False):self.changed(f'Element #{self.element} moved')
        self.drag_from = None

    # ---- edits ----
    def remember(self):
        self.history.append(copy.deepcopy(self.anim))
        del self.history[:-100]

    def edit(self, change, what):
        """Run change() on a copy; keep it when the result passes pae_anim.check."""
        before = copy.deepcopy(self.anim)
        try:
            change()
            pa.check(self.anim)
        except (FormatError, ValueError, IndexError) as error:
            self.anim = before
            messagebox.showerror('UI Layout', str(error), parent=self.window)
            return False
        if self.anim == before:return False
        self.history.append(before);del self.history[:-100]
        self.changed(what)
        return True

    def changed(self, what):
        self.status.configure(text=what)
        self.pending.configure(text='Not applied to the project yet.' if self.anim != self.saved else '')
        self.refresh_row();self.redraw()

    def commit_element(self):
        if self.element is None:return
        e = self.anim['elements'][self.element]
        def change():
            v = {k: var.get().strip() for k, (var, _) in self.fields.items()}
            e['ref'] = int(v['ref']);e['flags'] = int(v['flags'])
            e['size'] = (float(v['w']), float(v['h']))
            for k in ('rate', 'start', 'in', 'out'):e[k] = float(v[k])
        if self.edit(change, f'Element #{self.element} changed'):
            self.sprite = e['ref'] if e['type'] != 2 else None
            self.fill_sprite()
            if e['type'] == 2:self.fill_tree()
        self.fill_element()

    def key_entry(self):
        name = self.slot()
        time = float(self.key_time.get())
        values = tuple(float(x) for x in self.key_values.get().replace(';', ',').split(',') if x.strip())
        if len(values) != pa.VALUES[name]:raise ValueError(f'The {name} track needs {pa.VALUES[name]} value(s) per key')
        return time, values

    def add_key(self):
        if self.element is None:return
        e = self.anim['elements'][self.element];name = self.slot()
        t = round(self.local_time(), 4)
        if name in e['tracks']:
            values = pa.evaluate(e['tracks'][name], t)
        elif name == 'corners':
            w, h = e['size'];values = (0.0, 0.0, 0.0, h, w, h, w, 0.0)
        else:
            values = DEFAULTS[name]
        def change():
            keys = [k for k in e['tracks'].get(name, []) if k[0] != t] + [(max(0.0, t), tuple(values))]
            e['tracks'][name] = sorted(keys, key=lambda k: k[0])
        if self.edit(change, f'Key added to {name} of element #{self.element}'):self.fill_tracks()

    def set_key(self):
        if self.element is None:return
        e = self.anim['elements'][self.element];name = self.slot()
        def change():
            time, values = self.key_entry()
            keys = list(e['tracks'].get(name, []))
            if self.key is not None and self.key < len(keys):keys[self.key] = (time, values)
            else:keys = [k for k in keys if k[0] != time] + [(time, values)]
            e['tracks'][name] = sorted(keys, key=lambda k: k[0])
        if self.edit(change, f'{name} key set on element #{self.element}'):self.fill_tracks()

    def delete_key(self):
        if self.element is None or self.key is None:return
        e = self.anim['elements'][self.element];name = self.slot()
        def change():
            keys = list(e['tracks'][name]);del keys[self.key]
            if keys:e['tracks'][name] = keys
            else:del e['tracks'][name]
        if self.edit(change, f'{name} key deleted on element #{self.element}'):self.fill_tracks()

    def remove_track(self):
        if self.element is None:return
        e = self.anim['elements'][self.element];name = self.slot()
        if name in e['tracks'] and self.edit(lambda: e['tracks'].pop(name), f'{name} track removed from element #{self.element}'):
            self.fill_tracks()

    def commit_sprite(self):
        if self.sprite is None:return
        s = self.anim['sprites'][self.sprite]
        def change():
            v = {k: int(var.get().strip()) for k, (var, _) in self.sfields.items()}
            s['texture'] = max(0, self.texture.current())
            s['uv'] = (v['u'], v['v'], v['du'], v['dv']);s['size'] = (v['w'], v['h']);s['flags'] = v['flags']
        if self.edit(change, f'Sprite {self.sprite} changed'):
            self.fill_sprites();self.refresh_row()
        self.fill_sprite()

    def copy_sprite(self):
        if self.sprite is None:return
        def change():
            new = pa.add_sprite(self.anim, self.sprite)
            if self.element is not None and self.anim['elements'][self.element]['type'] != 2:
                self.anim['elements'][self.element]['ref'] = new
            self.sprite = new
        if self.edit(change, f'Sprite {len(self.anim["sprites"]) - 1} added'):
            self.fill_sprites();self.fill_element();self.fill_sprite();self.refresh_row()

    def undo(self):
        if not self.history:
            self.status.configure(text='Nothing to undo in this window');return
        self.anim = self.history.pop()
        self.after_replace('Undone')

    def after_replace(self, what):
        self.fill_tree();self.fill_sprites()
        if self.element is not None and self.element < len(self.anim['elements']) and self.anim['elements'][self.element]:
            self.fill_element();self.fill_tracks();self.fill_sprite()
        self.changed(what)

    def disc_version(self):
        if self.anim == self.disc_anim:
            self.status.configure(text='This is the disc\'s animation already');return
        self.remember();self.anim = copy.deepcopy(self.disc_anim)
        self.after_replace('Back to the disc\'s animation')

    def export(self):
        from pathlib import Path
        path = filedialog.asksaveasfilename(parent=self.window, title='Export the animation as JSON', defaultextension='.json',
                                            initialfile=Path(self.name).stem + '_layout.json', filetypes=[('JSON', '*.json')])
        if not path:return
        Path(path).write_text(pa.to_json(self.anim, self.name, [n for n, _ in self.textures]), encoding='utf-8')
        self.status.configure(text=f'Exported to {path}')

    def import_json(self):
        from pathlib import Path
        path = filedialog.askopenfilename(parent=self.window, title='Import an animation JSON', filetypes=[('JSON', '*.json')])
        if not path:return
        try:
            anim = pa.from_json(Path(path).read_text(encoding='utf-8'))
            if len(anim['elements']) != len(self.anim['elements']) or len(anim['sprites']) < len(self.anim['sprites']):
                raise FormatError('This file has other element numbers than the package (the game\'s code uses them): '
                                  'import a file exported from this package')
            if any(t['texture'] >= len(self.textures) for t in anim['sprites']):
                raise FormatError('A sprite names a texture this package does not have')
        except (OSError, FormatError) as error:
            messagebox.showerror('Import', str(error), parent=self.window);return
        self.remember();self.anim = anim
        self.after_replace(f'Imported {Path(path).name}')

    def apply(self):
        if self.anim == self.saved:
            self.status.configure(text='No changes to apply');return True
        try:
            pa.check(self.anim)
            changed = self.on_apply(self.anim) if self.on_apply else False
        except FormatError as error:
            messagebox.showerror('UI Layout', str(error), parent=self.window);return False
        if changed is False:
            return False
        self.saved = copy.deepcopy(self.anim)
        self.status.configure(text='Applied to the project (one Undo step in the main window)');self.pending.configure(text='')
        return True

    def close(self):
        self.playing = False
        if self.anim != self.saved:
            answer = messagebox.askyesnocancel('UI Layout', 'Apply the changes to the project before closing?', parent=self.window)
            if answer is None:return
            if answer and not self.apply():return
        self.window.destroy()


def _inside(corners, x, y):
    """Point in a convex or concave quad (even-odd)."""
    inside = False
    for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside
