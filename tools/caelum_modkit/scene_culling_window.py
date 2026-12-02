"""Scene-specific 3-D distance culling controls (shared Windows/Linux Tk UI)."""
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import PurePosixPath

from . import scene_culling

HELP = ('These settings affect only this scene.\n\n'
        'Culling skips drawing scenery that is far away from the camera, so the game has less to draw. '
        'Each piece of scenery is checked on its own: when the camera is farther from it than the distance you set (measured from the edge of the piece, height included), that piece is hidden. '
        'Scenery the camera is standing in is always drawn. '
        'The change is applied when you build the modpack.\n\n'
        'Turn this on before you import the scene from Blender. '
        'Keep each area as its own object in Blender; scenery that was joined into one object can only be shown or hidden as a whole. '
        'If you imported the scene before turning this on, import it again.\n\n'
        'Moving scenery and effects are not affected and work as in the original game. '
        'Characters, NPCs and placed objects are not affected either. '
        'This can make the game run more smoothly, but it does not lower memory use or loading times. '
        'Players need an up-to-date version of Caelum for this to work.')


class SceneCullingWindow:
    def __init__(self, parent, project, asset_id, changed):
        self.project, self.asset_id, self.changed = project, asset_id, changed
        asset = project.report['assets'][asset_id]
        name = PurePosixPath(asset['name']).name.lower()
        current = scene_culling.settings(project)
        self.window = tk.Toplevel(parent);self.window.title('Scene Culling')
        self.window.transient(parent)
        body = ttk.Frame(self.window,padding=16);body.pack(fill='both',expand=True)
        ttk.Label(body,text=asset['name']).pack(anchor='w')
        self.enabled = tk.BooleanVar(value=name in current)
        ttk.Checkbutton(body,text='Hide far-away scenery in this scene',variable=self.enabled).pack(anchor='w',pady=10)
        row = ttk.Frame(body);row.pack(fill='x')
        ttk.Label(row,text='Hide scenery farther than (game units)').pack(side='left')
        self.value = tk.StringVar(value=f'{current.get(name,800):g}')
        ttk.Entry(row,textvariable=self.value,width=12).pack(side='left',padx=8)
        ttk.Label(body,text=HELP,wraplength=650,justify='left').pack(fill='x',pady=14)
        buttons = ttk.Frame(body);buttons.pack(fill='x')
        ttk.Button(buttons,text='Cancel',command=self.window.destroy).pack(side='right')
        ttk.Button(buttons,text='Apply',command=self.apply).pack(side='right',padx=8)

    def apply(self):
        try:
            try:value = float(self.value.get()) if self.enabled.get() else 800
            except ValueError:raise ValueError('Culling distance must be between 1 and 100000 game units')
            if scene_culling.configure(self.project,self.asset_id,self.enabled.get(),value):self.changed()
            self.window.destroy()
        except Exception as error:messagebox.showerror('Scene Culling',str(error),parent=self.window)
