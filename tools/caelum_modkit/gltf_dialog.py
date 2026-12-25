"""The file dialog for character / NPC glTF export and import: a file field with Browse… (the system save / open
dialog, which cannot hold extra controls) and the option "Include animations (if found)", on by default.

The field starts empty; Export / Import stay disabled until it holds a valid full path: for export a .glb file name
in a folder that exists, for import an existing .glb file. Browse… opens the system dialog at the suggested folder
and file name."""
import os
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

LABEL = 'Include animations (if found)'


def valid(mode, text):
    """True when `text` is a full path the dialog can return for this mode."""
    text = (text or '').strip()
    if not text or not os.path.isabs(text):return False
    path = Path(text)
    if path.suffix.lower() != '.glb' or not path.stem:return False
    if mode == 'save':return path.parent.is_dir() and not path.is_dir()
    return path.is_file()


MATERIAL_TIP = ("Copies a Python script for Blender (4.2 or newer) to the clipboard. Import the exported .glb in Blender "
                "(File > Import > glTF 2.0), open the Scripting workspace (at the top of the window), click New in the Text Editor, paste (Ctrl+V) and "
                "press Run Script. It sets every material up the way the game draws it: transparency, glow (additive) and "
                "full-bright (unlit) parts, vertex colours multiplied onto the texture, cut-outs, both sides visible. For a "
                "scene it also sets the World colour to the scene's ambient light. It reads the Modkit's custom properties "
                "(caelum_render on each material, caelum_ambient on the sun) and is safe to run "
                "again after importing more files. Scrolling and flipbook textures are animated with drivers on the "
                "scene's current frame, so they play back without keyframes. It also repairs the shading once per mesh: "
                "it clears the custom normals, merges vertices by distance (0.0001 m) and recalculates the normals.")
REIMPORT_TIP = ("Copies a Python script for Blender (4.2 or newer) that prepares a scene for this import: run it in the Scripting "
                "workspace before exporting the .glb for the Modkit (File > Export > glTF 2.0, Include > Custom "
                "Properties on). It reads how each material is set up in Blender (transparency, glow, full-bright "
                "Emission, vertex colours, a tint, and scrolling or flipbook textures driven by the current frame) and "
                "writes the custom properties the Modkit's import reads, so a Blender scene that already looks right "
                "looks the same in game. Materials exported by the Modkit keep theirs until the Material Fix Script has "
                "rebuilt them. Objects named collision_… without a \"Collision flags 0x…\" material get the one that "
                "fits them best: floor (0x0101) when flat or facing up, wall (0x0120) when steep, split per face when "
                "they are both.")


def material_script():
    """The Blender material-fix script (blender_material_fix.py beside this file), as text."""
    return (Path(__file__).with_name('blender_material_fix.py')).read_text(encoding='utf-8')


def reimport_script():
    """The Blender reimport-properties script (blender_reimport_props.py beside this file), as text."""
    return (Path(__file__).with_name('blender_reimport_props.py')).read_text(encoding='utf-8')


def valid_folder(text):
    """True when `text` is the full path of a folder, or of one that can be made in an existing folder."""
    text = (text or '').strip()
    if not text or not os.path.isabs(text):return False
    path = Path(text)
    return path.is_dir() or not path.exists() and path.parent.is_dir()


def script_button(window, frame, buttons, mode):
    """Copy Material Fix Script (export) or Copy Reimport Script (import), with its "copied" line under the buttons."""
    from . import uistate
    copied = ttk.Label(frame, foreground='#2a6a2a');copied.grid(row=6, column=0, columnspan=3, sticky='e', pady=(6, 0))
    def copy(text, what):
        window.clipboard_clear();window.clipboard_append(text);window.update()
        copied.configure(text=what + ' copied: paste it in Blender\'s Text Editor and Run Script')
    if mode == 'save':
        button = ttk.Button(buttons, text='Copy Material Fix Script', command=lambda: copy(material_script(), 'Material fix script'))
        uistate.tooltip(button, MATERIAL_TIP)
    else:   # import: the script that prepares a Blender scene for it
        button = ttk.Button(buttons, text='Copy Reimport Script', command=lambda: copy(reimport_script(), 'Reimport script'))
        uistate.tooltip(button, REIMPORT_TIP)
    button.pack(side='left', padx=(18, 0))
    window.copy_buttons = [button]


def show(root, window, entry):
    """Place the dialog over the main window and wait until it closes."""
    window.update_idletasks()
    try:
        window.geometry(f'+{root.winfo_rootx() + 80}+{root.winfo_rooty() + 80}')
        window.grab_set()
    except tk.TclError:
        pass
    entry.focus_set()
    window.wait_window()


def ask_folder(root, title, names, suggestion='', include=True, available=True):
    """(folder, include_animations) for an export of several models, or None when cancelled. names: the files it will
    write; when the folder has some of them already, Export asks before replacing them. suggestion: the folder the field
    starts with (the last one used). available=False greys the checkbox out (scenes: their animations always come)."""
    window = tk.Toplevel(root)
    window.title(title);window.transient(root);window.resizable(True, False)
    frame = ttk.Frame(window, padding=14);frame.pack(fill='both', expand=True)
    frame.columnconfigure(1, weight=1)
    path = tk.StringVar(value=suggestion);animations = tk.BooleanVar(value=bool(include and available))
    result = {}
    ttk.Label(frame, text='Folder:').grid(row=0, column=0, sticky='w')
    entry = ttk.Entry(frame, textvariable=path, width=60);entry.grid(row=0, column=1, sticky='ew', padx=6)
    hint = ttk.Label(frame, foreground='#555');hint.grid(row=1, column=1, sticky='w', pady=(4, 0))

    def browse():
        chosen = filedialog.askdirectory(parent=window, title=title, mustexist=False,
                                         **({'initialdir': path.get().strip()} if os.path.isdir(path.get().strip()) else {}))
        if chosen:path.set(str(Path(chosen)))
    ttk.Button(frame, text='Browse…', command=browse).grid(row=0, column=2)
    check = ttk.Checkbutton(frame, text=LABEL, variable=animations);check.grid(row=2, column=1, sticky='w', pady=(10, 0))
    if not available:check.state(['disabled'])
    ttk.Label(frame, foreground='#555', wraplength=520, justify='left', text=(
        'Each model is saved as its own .glb file, named after the model.')).grid(row=3, column=1, sticky='w', pady=(4, 0))
    buttons = ttk.Frame(frame);buttons.grid(row=4, column=0, columnspan=3, sticky='e', pady=(14, 0))

    def accept():
        text = path.get().strip()
        if not valid_folder(text):return
        there = [name for name in names if (Path(text) / name).exists()]
        if there and not messagebox.askokcancel(title, f'{len(there)} of the {len(names)} files are already in this folder and will be replaced.',
                                                parent=window):
            return
        result['value'] = (text, animations.get());window.destroy()
    action = ttk.Button(buttons, text='Export', command=accept);action.pack(side='left', padx=(0, 6))
    ttk.Button(buttons, text='Cancel', command=window.destroy).pack(side='left')
    script_button(window, frame, buttons, 'save')

    def update(*_):
        ok = valid_folder(path.get())
        action.state(['!disabled'] if ok else ['disabled'])
        hint.configure(text=f'Saves {len(names)} files to this folder' if ok else 'Choose a folder with Browse…')
    path.trace_add('write', update);update()
    window.bind('<Return>', lambda e: accept());window.bind('<Escape>', lambda e: window.destroy())
    show(root, window, entry)
    return result.get('value')


def ask(root, title, mode, suggestion='', include=True, available=True, note=''):
    """(path, include_animations) or None when cancelled. mode 'save' (export) or 'open' (import); suggestion: the
    folder / file name Browse… starts with (not put in the field). available=False greys the checkbox out (a model with
    no animations; the answer is then False); note: one more line under it (what the animations are for this model)."""
    window = tk.Toplevel(root)
    window.title(title)
    window.transient(root)
    window.resizable(True, False)
    frame = ttk.Frame(window, padding=14);frame.pack(fill='both', expand=True)
    frame.columnconfigure(1, weight=1)
    path = tk.StringVar(value='');animations = tk.BooleanVar(value=include)
    result = {}
    ttk.Label(frame, text='File:').grid(row=0, column=0, sticky='w')
    entry = ttk.Entry(frame, textvariable=path, width=60);entry.grid(row=0, column=1, sticky='ew', padx=6)
    hint = ttk.Label(frame, foreground='#555');hint.grid(row=1, column=1, sticky='w', pady=(4, 0))

    def browse():
        start = Path(path.get().strip()) if valid(mode, path.get()) else Path(suggestion) if suggestion else None
        options = dict(parent=window, title=title, filetypes=[('glTF binary', '*.glb')])
        if start is not None:
            if suggestion.endswith(('/', chr(92))) and start == Path(suggestion):
                options.update(initialdir=str(start))
            else:
                if str(start.parent) not in ('', '.'):options['initialdir'] = str(start.parent)
                options['initialfile'] = start.name
        chosen = (filedialog.asksaveasfilename(defaultextension='.glb', **options) if mode == 'save'
                  else filedialog.askopenfilename(**options))
        if chosen:
            if mode == 'save' and not chosen.lower().endswith('.glb'):chosen += '.glb'
            path.set(str(Path(chosen)))
    ttk.Button(frame, text='Browse…', command=browse).grid(row=0, column=2)
    check = ttk.Checkbutton(frame, text=LABEL, variable=animations);check.grid(row=2, column=1, sticky='w', pady=(10, 0))
    if not available:
        animations.set(False);check.state(['disabled'])
    if note:
        ttk.Label(frame, text=note, foreground='#7a4a00', wraplength=520, justify='left').grid(row=5, column=1, sticky='w', pady=(6, 0))
    if mode == 'save' or available:ttk.Label(frame, foreground='#555', wraplength=520, justify='left', text=(
        ('You can find the animations in Blender\'s NLA editor or the Dope Sheet\'s Action Editor after importing the .GLB'
         if available else 'This model has no animations: the file holds the model and its textures.')
        if mode == 'save' else
        'Import: changed animations are written back to their motions. Animations the file does not have, or all of '
        'them when this is off, leave the game\'s motions as they are.')).grid(row=3, column=1, sticky='w', pady=(4, 0))
    buttons = ttk.Frame(frame);buttons.grid(row=4, column=0, columnspan=3, sticky='e', pady=(14, 0))

    def accept():
        if not valid(mode, path.get()):return
        result['value'] = (str(Path(path.get().strip())), animations.get());window.destroy()
    action = ttk.Button(buttons, text='Export' if mode == 'save' else 'Import', command=accept)
    action.pack(side='left', padx=(0, 6))
    ttk.Button(buttons, text='Cancel', command=window.destroy).pack(side='left')
    script_button(window, frame, buttons, mode)

    def update(*_):
        ok = valid(mode, path.get())
        action.state(['!disabled'] if ok else ['disabled'])
        if ok:
            hint.configure(text=('Saves to ' if mode == 'save' else 'Reads ') + str(Path(path.get().strip())))
        elif path.get().strip():
            hint.configure(text='Not a valid file: ' + ('choose a folder and .glb file name with Browse…' if mode == 'save'
                                                        else 'choose an existing .glb file with Browse…'))
        else:
            hint.configure(text='Choose the file with Browse…')
    path.trace_add('write', update);update()
    window.bind('<Return>', lambda e: accept());window.bind('<Escape>', lambda e: window.destroy())
    show(root, window, entry)
    return result.get('value')
