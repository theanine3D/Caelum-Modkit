"""Export Placements GLB options: what each placement is drawn with (a small modal window, OK / Cancel)."""
import tkinter as tk
from tkinter import ttk

from . import uistate

CHOICES = ("Arrows Only", "Meshes + Textures")
EXPLAIN = {
    "Arrows Only": "One arrow per placement, pointing where its NPC or object faces. Light and quick to edit.",
    "Meshes + Textures": "Each placement is drawn with its NPC or prop model and textures, turned as the game turns it. "
                         "Move and turn the placement object (named with its number), not the model inside it. "
                         "Placements without a known model keep their arrow.",
}
NOTE = ("The file holds the placements only: import it into the Blender file of the scene (Export glTF… on the "
        "scene's render file) and they stand where the scene puts them. Import Placements GLB… reads positions, "
        "facing and custom properties, never the models' geometry.")


def ask(root, initial="Arrows Only", sections=None):
    """"Arrows Only" / "Meshes + Textures", or None when cancelled. sections: [(index, label)] of an Episode I&II quest
    file; then the result is (choice, section index), the section picked in a list above the choice."""
    window = tk.Toplevel(root)
    window.title("Export Placements GLB")
    window.transient(root)
    window.resizable(False, False)
    frame = ttk.Frame(window, padding=14);frame.pack(fill="both", expand=True)
    section_box = None
    if sections:   # a quest file: one section (a floor's objects or enemies) per GLB
        top = ttk.Frame(frame);top.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Label(top, text="Section:").pack(side="left")
        section_box = ttk.Combobox(top, values=[label for _, label in sections], state="readonly", width=52)
        section_box.pack(side="left", padx=(8, 0));section_box.current(0)
    row0 = 1 if sections else 0
    ttk.Label(frame, text="Show the placements as:").grid(row=row0, column=0, sticky="w")
    choice = tk.StringVar(value=initial if initial in CHOICES else CHOICES[0])
    box = ttk.Combobox(frame, textvariable=choice, values=CHOICES, state="readonly", width=24)
    box.grid(row=row0, column=1, sticky="w", padx=(8, 0))
    explain = tk.StringVar(value=EXPLAIN[initial if initial in CHOICES else CHOICES[0]])
    ttk.Label(frame, textvariable=explain, wraplength=420, justify="left").grid(row=row0 + 1, column=0, columnspan=2, sticky="w", pady=(10, 0))
    ttk.Label(frame, text=NOTE, wraplength=420, justify="left", foreground="#555").grid(row=row0 + 2, column=0, columnspan=2, sticky="w", pady=(8, 0))
    box.current(CHOICES.index(initial) if initial in CHOICES else 0)   # by index: the shown values may be translated (i18n)
    box.bind("<<ComboboxSelected>>", lambda _: explain.set(EXPLAIN[CHOICES[max(0, box.current())]]))
    result = {}
    buttons = ttk.Frame(frame);buttons.grid(row=row0 + 3, column=0, columnspan=2, sticky="e", pady=(12, 0))
    def ok():
        choice = CHOICES[max(0, box.current())]
        result["value"] = (choice, sections[max(0, section_box.current())][0]) if sections else choice
        window.destroy()
    ttk.Button(buttons, text="OK", command=ok).pack(side="left", padx=(0, 6))
    ttk.Button(buttons, text="Cancel", command=window.destroy).pack(side="left")
    window.bind("<Return>", lambda _: ok());window.bind("<Escape>", lambda _: window.destroy())
    uistate.center(window, 520 if sections else 470, 270 if sections else 230)
    window.grab_set();box.focus_set()
    root.wait_window(window)
    return result.get("value")
