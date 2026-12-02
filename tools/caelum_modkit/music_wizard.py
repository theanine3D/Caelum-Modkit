"""New Music wizard (Audio tab tool): a new music track from a WAV (or an MP3 when FFmpeg is installed).

Steps: welcome (this project's new music, with Rename and Remove), audio file, name (file name, the label the jukebox
shows, "also a jukebox song"), summary. Finish encodes the ADX as Add Track does and adds it to the project's music
list with the next free music number (music_list.new_music, one Undo step). The track then plays as a story chapter's
city music (Choose Track… on its row), a battle stage's music, or a jukebox song (Edit Jukebox…). How Caelum uses it:
music_list."""

from .scroll_frame import add_scrollbars
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, simpledialog, filedialog

from . import music_list
from .formats import FormatError

STEPS = ('Welcome', 'Audio file', 'Name', 'Summary')
SIDEBAR = '#22344f'


class MusicWizard:
    def __init__(self, root, report, project, on_done=None):
        if project is None:
            raise FormatError('Open or create a project first: new music is part of a project')
        self.report, self.project, self.on_done = report, project, on_done
        self.window = window = tk.Toplevel(root)
        window.title('New Music')
        from . import uistate
        uistate.center(window, 860, 560, (740, 500));window.minsize(740, 500)
        window.columnconfigure(1, weight=1);window.rowconfigure(0, weight=1)
        side = tk.Frame(window, background=SIDEBAR, width=190);side.grid(row=0, column=0, sticky='ns');side.pack_propagate(False)
        window.columnconfigure(0, minsize=190)
        tk.Label(side, text='New Music', fg='white', bg=SIDEBAR, font=('TkDefaultFont', 13, 'bold'), anchor='w').pack(fill='x', padx=14, pady=(18, 14))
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
        self.path = tk.StringVar()
        self.wav = None
        self.audio_note = tk.StringVar(value='No file chosen yet.')
        self.file_name = tk.StringVar()
        self.label = tk.StringVar()
        self.jukebox = tk.BooleanVar(value=True)
        self.step = 0
        self.show()

    # ---- navigation
    def go(self, delta):
        try:
            if delta > 0:
                self.check_step()
        except FormatError as error:
            messagebox.showerror('New Music', str(error), parent=self.window);return
        self.step = max(0, min(len(STEPS) - 1, self.step + delta))
        self.show()

    def show(self):
        for i, label in enumerate(self.step_labels):
            label.configure(fg='white' if i == self.step else '#c9d3e3', font=('TkDefaultFont', 10, 'bold' if i == self.step else 'normal'))
        if self.content is not None:
            self.content.destroy()
        self.content = ttk.Frame(self.body);self.content.grid(row=1, column=0, sticky='nsew');self.content.columnconfigure(1, weight=1)
        self.heading.configure(text=STEPS[self.step])
        getattr(self, 'page_' + STEPS[self.step].lower().replace(' ', '_'))(self.content)
        self.back.state(['!disabled'] if self.step else ['disabled'])
        self.next.state(['!disabled'] if self.step < len(STEPS) - 1 else ['disabled'])
        self.finish.state(['!disabled'] if self.step == len(STEPS) - 1 else ['disabled'])

    def check_step(self):
        name = STEPS[self.step]
        if name == 'Welcome' and music_list.free_number(music_list.load(self.project)) is None:
            raise FormatError(f'This project already uses every music number up to {music_list.LAST_MUSIC}')
        if name == 'Audio file' and self.wav is None:
            raise FormatError('Choose a WAV file (or an MP3 file when FFmpeg is installed)')
        if name == 'Name':
            if not music_list.NEW_FILE_NAME.fullmatch(self.file_name.get().strip()):
                raise FormatError("A new track's file name is 1 to 27 letters, digits or _ followed by .adx")
            if music_list.track_exists(self.report, self.project, self.file_name.get().strip()):
                raise FormatError('A track of that name already exists; choose another file name')
            music_list.check_label(self.label.get())

    # ---- pages
    def page_welcome(self, f):
        ttk.Label(f, wraplength=600, justify='left', text=(
            'New Music adds a music track the game never had, from a WAV file (or an MP3 file when FFmpeg is installed). '
            'It gets a music number from 10 up and a label, and joins the game\'s music list through the modpack\'s '
            'caelum_music.txt, which Caelum reads:\n'
            '  - a story chapter\'s city plays it: Choose Track… on the chapter\'s row (Music > By scene > Story city);\n'
            '  - a battle stage plays it: Choose Track… on the stage\'s row (Battle stages);\n'
            '  - the online lobby jukebox lists it: Edit Jukebox… (or tick the box on the Name page).')).grid(row=0, column=0, columnspan=3, sticky='w')
        made = music_list.load(self.project)['music']
        ttk.Label(f, text=f"This project's new music ({len(made)}):").grid(row=1, column=0, sticky='w', pady=(14, 4))
        box = tk.Listbox(f, height=6, activestyle='none', exportselection=False);box.grid(row=2, column=0, columnspan=3, sticky='nsew')
        add_scrollbars(box)
        numbers = sorted(made)
        for number in numbers:
            file, label = made[number]
            box.insert('end', f'Music {number}: {label}  ({file})')
        def chosen():
            return numbers[box.curselection()[0]] if box.curselection() else None
        def remove():
            number = chosen()
            if number is None:
                return
            if not messagebox.askyesno('New Music', f'Remove music {number}, its jukebox and battle uses and its track file '
                                       'from the project? Undo brings it back.', parent=self.window):
                return
            try:
                music_list.remove_music(self.project, number)
            except FormatError as error:
                messagebox.showerror('New Music', str(error), parent=self.window);return
            if self.on_done:
                self.on_done(None)
            self.show()
        def rename():
            number = chosen()
            if number is None:
                return
            label = simpledialog.askstring('New Music', f'Label of music {number}:', initialvalue=made[number][1], parent=self.window)
            if label is None:
                return
            try:
                music_list.rename_music(self.project, number, label)
            except FormatError as error:
                messagebox.showerror('New Music', str(error), parent=self.window);return
            if self.on_done:
                self.on_done(None)
            self.show()
        ttk.Button(f, text='Rename selected…', command=rename).grid(row=3, column=0, sticky='w', pady=6)
        ttk.Button(f, text='Remove selected', command=remove).grid(row=3, column=1, sticky='w', pady=6, padx=6)

    def page_audio_file(self, f):
        ttk.Label(f, text='Audio file:').grid(row=0, column=0, sticky='w')
        ttk.Entry(f, textvariable=self.path, width=60, state='readonly').grid(row=0, column=1, sticky='ew', padx=6)
        ttk.Button(f, text='Browse…', command=self.browse).grid(row=0, column=2, sticky='w')
        ttk.Label(f, textvariable=self.audio_note, foreground='#555').grid(row=1, column=1, columnspan=2, sticky='w', pady=(6, 0))
        mp3 = ('MP3 files are decoded by FFmpeg (found on this computer).' if music_list.ffmpeg_path() else
               'MP3 files need FFmpeg, which is not installed (or not on PATH): use a WAV file, or install FFmpeg and restart '
               'the Modkit.')
        ttk.Label(f, foreground='#555', wraplength=600, justify='left', text=(
            'A WAV keeps its own rate (4,000 to 96,000 Hz) and 1 or 2 channels; other WAVs are converted to stereo at '
            '48,000 Hz by FFmpeg. The whole track loops, unless the WAV has a loop of its own (smpl chunk). ')
            ).grid(row=2, column=0, columnspan=3, sticky='w', pady=(14, 0))
        ttk.Label(f, foreground='#555', wraplength=600, justify='left', text=mp3).grid(row=3, column=0, columnspan=3, sticky='w', pady=(6, 0))

    def browse(self):
        path = filedialog.askopenfilename(title='New Music: choose an audio file', filetypes=music_list.audio_types(), parent=self.window)
        if not path:
            return
        try:
            wav = music_list.read_audio(path)
            note = music_list.describe_audio(wav)
        except (FormatError, OSError) as error:
            messagebox.showerror('New Music', str(error), parent=self.window);return
        self.path.set(path);self.wav = wav
        self.audio_note.set(note)
        if not self.file_name.get():
            self.file_name.set(music_list.suggest_name(self.project, Path(path).stem))
        if not self.label.get():
            self.label.set(Path(path).stem.replace('_', ' ')[:music_list.LABEL_MAX])

    def page_name(self, f):
        number = music_list.free_number(music_list.load(self.project))
        ttk.Label(f, text=f'Music number: {number}').grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(f, text='Track file name:').grid(row=1, column=0, sticky='w', pady=(12, 0))
        ttk.Entry(f, textvariable=self.file_name, width=34).grid(row=1, column=1, sticky='w', padx=(8, 0), pady=(12, 0))
        ttk.Label(f, text='Label (jukebox menu):').grid(row=2, column=0, sticky='w', pady=(8, 0))
        entry = ttk.Entry(f, textvariable=self.label, width=44);entry.grid(row=2, column=1, sticky='w', padx=(8, 0), pady=(8, 0))
        entry.focus_set()
        ttk.Checkbutton(f, text='Also add it to the lobby jukebox', variable=self.jukebox).grid(row=3, column=1, sticky='w', padx=(8, 0), pady=(10, 0))
        ttk.Label(f, foreground='#555', wraplength=600, justify='left', text=(
            f'The file name: 1 to 27 letters, digits or _, then .adx; the game finds it in the modpack by this name. The '
            f'label: up to {music_list.LABEL_MAX} characters, shown in the jukebox menu and in the Modkit; Latin letters with '
            'accents show on European game languages, Japanese on a Japanese game.')).grid(row=4, column=0, columnspan=2, sticky='w', pady=(14, 0))

    def page_summary(self, f):
        number = music_list.free_number(music_list.load(self.project))
        text = (f'Music {number}: {self.label.get().strip()}\n'
                f'Track file: {self.file_name.get().strip()} ({self.audio_note.get()})\n'
                f'Lobby jukebox: {"yes, as the next added song" if self.jukebox.get() else "no (Edit Jukebox… can add it later)"}\n\n'
                'Finish encodes the track as ADX and adds it to the project (Undo removes it). It appears under Music > '
                f'Tracks. To play it in a story chapter\'s city, use Choose Track… on the chapter\'s row; quest scripts call '
                f'it with set_bgm {number}. Save the project and build the modpack; Caelum reads caelum_music.txt from it.')
        ttk.Label(f, text=text, wraplength=600, justify='left').grid(row=0, column=0, sticky='w')

    # ---- result
    def done(self):
        try:
            number, asset_id, note = music_list.new_music(self.project, self.file_name.get().strip(), self.wav, self.label.get(),
                                                          jukebox=self.jukebox.get())
        except FormatError as error:
            messagebox.showerror('New Music', str(error), parent=self.window);return
        self.window.destroy()
        if self.on_done:
            self.on_done((number, asset_id, note))
