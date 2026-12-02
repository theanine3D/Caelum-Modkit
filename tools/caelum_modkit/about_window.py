"""File > About the Modkit…: the Modkit's logo (Caelum's icon in red, res/caelum_modkit.png), what it is, its
version and creator, and View on GitHub (the Caelum project page in the default browser). One window at a time."""
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk

from . import VERSION

GITHUB_URL = "https://github.com/theanine3D/Caelum-Modkit"
CREATOR = "Theanine3D"
DESCRIPTION = ("A mod editor for Caelum, the PC version of Phantasy Star Online Episode III: C.A.R.D. Revolution. "
               "Browse the game disc, edit its textures, models, scenes, cards, text, battle data and story, and build "
               "modpacks that Caelum installs. The disc image itself is never changed.")


def open_github():
    """The Caelum project page in the default browser (False when no browser could be started)."""
    try:
        return bool(webbrowser.open(GITHUB_URL, new=2))
    except webbrowser.Error:
        return False


class AboutWindow:
    def __init__(self, root):
        self.window = window = tk.Toplevel(root)
        window.title("About Caelum Modkit")
        window.transient(root)
        window.resizable(False, False)
        body = ttk.Frame(window, padding=20);body.pack(fill="both", expand=True)
        self.logo = None
        try:
            self.logo = tk.PhotoImage(file=str(Path(__file__).with_name("res") / "caelum_modkit.png")).subsample(2)
            window._logo = self.logo   # the image lives as long as the window, not only this object
            ttk.Label(body, image=self.logo).pack(pady=(0, 10))
        except (tk.TclError, OSError):
            pass   # the text says it all without the logo
        ttk.Label(body, text="Caelum Modkit", font=("TkDefaultFont", 14, "bold")).pack()
        ttk.Label(body, text=f"Version {VERSION}").pack(pady=(2, 10))
        ttk.Label(body, text=DESCRIPTION, wraplength=380, justify="center").pack()
        ttk.Label(body, text=f"Created by {CREATOR}").pack(pady=(10, 14))
        buttons = ttk.Frame(body);buttons.pack()
        self.github_button = ttk.Button(buttons, text="View on GitHub", command=open_github)
        self.github_button.pack(side="left", padx=4)
        ttk.Button(buttons, text="Close", command=window.destroy).pack(side="left", padx=4)
        window.bind("<Escape>", lambda event: window.destroy())
        window.update_idletasks()
        # Centred over the Modkit window.
        x = root.winfo_rootx() + (root.winfo_width() - window.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + (root.winfo_height() - window.winfo_reqheight()) // 3
        window.geometry(f"+{max(x, 0)}+{max(y, 0)}")
