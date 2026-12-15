"""Build Modpack window: the build runs in a worker thread (Project.build with a progress callback) while this modal
window shows a progress bar and what is being built, then the result (or the error). Cancel stops it between steps;
no ZIP is left behind. Tk is only touched on the UI thread: the worker posts to a queue the window polls. After a
successful build, Test in Caelum (testing.launch) starts Caelum straight into the game with this modpack (Episode III
packs only: Caelum runs Episode III)."""
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk


from . import console_log


class Cancelled(Exception):
    pass


def summary(project, path, overrides):
    """The one-line result of Build Modpack (also the main status bar; the window shows one piece per line). Pieces
    joined with " · ", each one its own translation table entry (i18n translates a text piece by piece)."""
    entries = getattr(project, "last_build_online", [])
    offline = [name for name, online in entries if not online]
    parts = ["Modpack built", str(path), f"{len(overrides)} entries (PNG textures and card data)"]
    if offline:
        names = ", ".join(offline[:4]) + (" …" if len(offline) > 4 else "")
        parts.append(f"Online: {len(entries) - len(offline)} kept, {len(offline)} offline only (gameplay: {names})")
    elif entries:
        parts.append("Everything in it stays active online (looks and sound only)")
    server = getattr(project, "last_server_pack", None)
    if server:   # server modpack (server_pack.py): what the server admin needs
        parts += [f"Server modpack: {server['zip']}", f"SHA-256 for the server's caelum-modpacks.txt: {server['sha256']}",
                  f"Line for the server's caelum-server-keys.txt (secret; Copy Key Line): {server['key_line']}",
                  "Test in Caelum uses the plain pack."]
    return " · ".join(parts)


def open_folder(path, itself=False):
    folder = str(Path(path) if itself else Path(path).parent)
    if sys.platform == "win32":
        os.startfile(folder)   # noqa: S606 - the user's own build folder
    else:
        subprocess.Popen(["xdg-open", folder], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class BuildWindow:
    POLL_MS = 50

    def __init__(self, root, project, path, on_done=None, start=True, mode="modpack"):
        self.project, self.path, self.on_done, self.mode = project, path, on_done, mode
        self.events = queue.Queue()
        self.cancel_requested = threading.Event()
        self.finished = False
        self.window = window = tk.Toplevel(root)
        window.title("Build Modpack")
        window.transient(root)
        window.resizable(False, False)
        window.protocol("WM_DELETE_WINDOW", self.close)
        body = ttk.Frame(window, padding=16);body.pack(fill="both", expand=True)
        self.heading = tk.StringVar(value=f"Building {Path(path).name}")
        ttk.Label(body, textvariable=self.heading, font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        self.bar = ttk.Progressbar(body, orient="horizontal", length=460, mode="determinate", maximum=1000)
        self.bar.pack(fill="x", pady=(10, 6))
        self.message = tk.StringVar(value="Starting…")
        ttk.Label(body, textvariable=self.message, wraplength=460, justify="left").pack(anchor="w", fill="x")
        self.detail = tk.Text(body, height=7, width=62, wrap="word", relief="flat", borderwidth=0, font="TkDefaultFont")
        self.buttons = ttk.Frame(body);self.buttons.pack(anchor="e", pady=(12, 0))
        self.cancel_button = ttk.Button(self.buttons, text="Cancel", command=self.cancel)
        self.cancel_button.pack(side="left")
        window.grab_set()
        self.result = None
        if start:
            self.thread = threading.Thread(target=self.work, name="caelum-build", daemon=True)
            self.thread.start()
            window.after(self.POLL_MS, self.poll)

    # ---- worker thread ----
    def progress(self, fraction, message):
        if self.cancel_requested.is_set():
            raise Cancelled()
        console_log.debug("Build %3d%%: %s", int(fraction * 100), message)
        self.events.put(("progress", fraction, message))

    def work(self):
        console_log.info("Build started: %s (%s)", self.path, self.mode)
        try:
            overrides = self.project.build(self.path, progress=self.progress)
            console_log.info("Build wrote %s (%s entries)", self.path, len(overrides))
            self.events.put(("done", True, summary(self.project, self.path, overrides)))
        except Cancelled:
            console_log.info("Build cancelled")
            self.events.put(("done", None, "Build cancelled. No modpack was written."))
        except Exception as error:   # shown in the window: any failure ends the build
            console_log.error("Build failed: %s", error, exc_info=True)
            self.events.put(("done", False, str(error) or type(error).__name__))

    # ---- UI thread ----
    def poll(self):
        if not self.window.winfo_exists():
            return
        last = None
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "progress":
                    last = event
                else:
                    if last:self.show_progress(*last[1:])
                    self.finish(event[1], event[2]);return
        except queue.Empty:
            pass
        if last:
            self.show_progress(*last[1:])
        self.window.after(self.POLL_MS, self.poll)

    def show_progress(self, fraction, message):
        self.bar.configure(value=max(0, min(1000, int(fraction * 1000))))
        self.message.set(message)

    def finish(self, ok, text):
        self.finished = True;self.result = (ok, text)
        self.cancel_button.destroy()
        if ok:
            self.heading.set("Modpack built")
            self.bar.configure(value=1000)
            self.message.set(f"Saved {self.path}")
            from . import game_profiles
            if not game_profiles.is_ep12(self.project.report):   # (Caelum runs Episode III packs only)
                self.test_button = ttk.Button(self.buttons, text="Test in Caelum", command=self.test)
                self.test_button.pack(side="left", padx=(0, 6))
            ttk.Button(self.buttons, text="Open Folder", command=lambda: open_folder(self.path)).pack(side="left", padx=(0, 6))
            server = getattr(self.project, "last_server_pack", None)
            if server:
                self.detail.configure(height=14)
                ttk.Button(self.buttons, text="Copy Key Line", command=lambda: self.copy(server["key_line"])).pack(side="left", padx=(0, 6))
        elif ok is None:
            self.heading.set("Build cancelled");self.message.set(text)
        else:
            self.heading.set("Build failed")
            self.message.set("The modpack was not written:")
        if ok is not None:
            self.detail.pack(fill="x", pady=(8, 0), before=self.buttons)
            from .i18n import tr_text
            self.detail.insert("1.0", tr_text(text if not ok else text.replace(" · ", "\n")))
            self.detail.configure(state="disabled", foreground="#1b5e20" if ok else "#a00000",
                                  background=self.window.cget("background") if hasattr(self.window, "cget") else "white")
        close = ttk.Button(self.buttons, text="Close", command=self.close);close.pack(side="left");close.focus_set()
        if self.on_done:
            self.on_done(bool(ok), text)

    def test(self):
        """Start Caelum straight into the game with this modpack installed and enabled (testing.launch: a test mods
        folder, copies of the player's memory cards, the launcher menu skipped)."""
        from tkinter import messagebox
        from . import testing
        try:
            run = testing.launch(self.project, self.path)
        except Exception as error:
            messagebox.showerror("Test in Caelum", str(error), parent=self.window);return
        self.message.set(f"Caelum is starting with {Path(self.path).name} (test files: {run}).")

    def copy(self, text):
        self.window.clipboard_clear()
        self.window.clipboard_append(text)
        self.message.set("Key line copied. Give it only to the server's admin.")

    def cancel(self):
        if not self.finished:
            self.cancel_requested.set()
            self.message.set("Cancelling after the current step…")
            self.cancel_button.state(["disabled"])

    def close(self):
        if not self.finished:   # the window stays while the build runs (closing it asks to cancel)
            self.cancel();return
        self.window.grab_release();self.window.destroy()
