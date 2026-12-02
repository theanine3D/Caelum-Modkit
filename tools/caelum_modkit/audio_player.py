"""Audio tab player: play/pause, previous/next, stop and seek through audio_backend."""
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk

from . import audio_backend, uistate


def clock(milliseconds):
    minutes, seconds = divmod(milliseconds//1000, 60)
    return f"{minutes}:{seconds:02d}"


class AudioPlayer(ttk.Frame):
    """load(asset id, token) must decode off the UI thread and call loaded/failed(token, ...) on it."""
    def __init__(self, parent, tracks, selected, select, load, version, mci=None):
        super().__init__(parent, padding=16)
        self.tracks, self.selected, self.select, self.load, self.version = tracks, selected, select, load, version
        self.mci = mci or audio_backend.create()
        self.state = "stopped"     # stopped, loading, playing, paused
        self.track = self.track_version = None
        self.length = self.token = 0
        self.resume_at = None
        self.dragging = False
        self.folder = tempfile.TemporaryDirectory(prefix="caelum_player_")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.rowconfigure(4, weight=1)
        self.title = tk.StringVar(value="Select a track")
        ttk.Label(self, textvariable=self.title, font=("Segoe UI", 14), anchor="center").grid(row=1, column=0, sticky="ew", pady=(0, 10))
        bar = ttk.Frame(self)
        bar.grid(row=2, column=0, sticky="ew")
        bar.columnconfigure(1, weight=1)
        self.time = tk.StringVar(value="0:00")
        self.total = tk.StringVar(value="0:00")
        ttk.Label(bar, textvariable=self.time, width=6).grid(row=0, column=0)
        self.seek = ttk.Scale(bar, from_=0, to=1, orient="horizontal")
        self.seek.grid(row=0, column=1, sticky="ew", padx=6)
        self.seek.bind("<ButtonPress-1>", self.seek_press)
        self.seek.bind("<ButtonRelease-1>", self.seek_release)
        ttk.Label(bar, textvariable=self.total, width=6).grid(row=0, column=2)
        controls = ttk.Frame(self)
        controls.grid(row=3, column=0, pady=12)
        self.previous_button = ttk.Button(controls, text="⏮ Previous", command=lambda: self.step(-1))
        self.play_button = ttk.Button(controls, text="▶ Play", width=10, command=self.play_pause)
        self.next_button = ttk.Button(controls, text="Next ⏭", command=lambda: self.step(1))
        self.stop_button = ttk.Button(controls, text="⏹ Stop", command=self.stop)
        for button in (self.previous_button, self.play_button, self.next_button, self.stop_button):
            button.pack(side="left", padx=4)
        self.message = tk.StringVar()
        ttk.Label(self, textvariable=self.message, anchor="center", wraplength=520).grid(row=4, column=0, sticky="new")

    def play_pause(self):
        chosen = self.selected()
        if self.state == "playing":
            self.mci.pause()
            self.state = "paused"
        elif self.state == "paused" and chosen in (None, self.track):
            self.mci.play()
            self.state = "playing"
        elif chosen is not None:
            self.start(chosen)
        self.update_controls()

    def start(self, asset_id):
        """Play from the start; the WAV is reused unless the project's version of the track changed."""
        self.message.set("")
        if asset_id == self.track and self.track_version == self.version(asset_id) and self.state != "loading":
            self.safely(lambda: self.mci.play(0))
            self.state = "playing"
            return
        self.unload()
        self.token += 1
        self.state = "loading"
        self.load(asset_id, self.token)

    def loaded(self, token, asset_id, wav, name, version):
        if token != self.token or self.state != "loading":
            return
        path = Path(self.folder.name) / f"track{token}.wav"
        def begin():
            path.write_bytes(wav)
            self.length = self.mci.open(path)
            self.mci.play()
            self.state = "playing"
        self.track, self.track_version = asset_id, version
        self.title.set(name)
        self.state = "stopped"
        self.safely(begin)
        self.seek.configure(to=max(1, self.length))
        self.total.set(clock(self.length))
        self.update_controls()

    def failed(self, token, text):
        if token == self.token:
            self.state = "stopped"
            self.message.set(f"Can't play this track: {text}")
            self.update_controls()

    def safely(self, action):
        try:
            action()
        except OSError as error:
            self.state = "stopped"
            self.message.set(f"Could not play this audio: {error}")

    def stop(self):
        if self.state in ("playing", "paused"):
            self.safely(self.mci.stop)
        self.token += 1
        self.state = "stopped"
        self.resume_at = None
        self.seek.set(0)
        self.time.set("0:00")
        self.update_controls()

    def unload(self):
        self.mci.close()
        self.track = self.track_version = None
        self.length = 0
        self.seek.set(0)
        self.time.set("0:00")
        self.total.set("0:00")

    def step(self, direction):
        tracks = self.tracks()
        if not tracks:
            return
        current = self.selected()
        if current in tracks:
            target = tracks[(tracks.index(current)+direction) % len(tracks)]
        else:
            target = tracks[0 if direction > 0 else -1]
        keep_playing = self.state in ("playing", "loading")
        self.select(target)
        if keep_playing:
            self.start(target)
        elif self.state == "paused":
            self.stop()
        self.update_controls()

    def seek_press(self, _):
        self.dragging = True

    def seek_release(self, event):
        self.dragging = False
        if self.state not in ("playing", "paused") or not self.length:
            return
        width = max(1, self.seek.winfo_width())
        target = int(min(max(event.x/width, 0), 1)*self.length)
        self.seek.set(target)
        self.time.set(clock(target))
        if self.state == "playing":
            self.safely(lambda: self.mci.play(target))
        else:
            self.safely(lambda: self.mci.seek(target))

    def tick(self):
        """Called from the window's poll: follows playback and drops a track whose edit changed."""
        if self.track is not None and self.state in ("playing", "paused") and self.version(self.track) != self.track_version:
            self.stop()
            self.unload()
            self.message.set("The track changed; press Play to hear the new version.")
        if self.state == "playing":
            try:
                if self.mci.stopped():
                    self.stop()
                elif not self.dragging:
                    position = self.mci.position()
                    self.seek.set(position)
                    self.time.set(clock(position))
            except OSError as error:
                self.state = "stopped"
                self.message.set(f"Could not play this audio: {error}")
        self.update_controls()

    def update_controls(self):
        chosen = self.selected()
        self.play_button.configure(text="⏸ Pause" if self.state == "playing" else "▶ Play")
        if self.state == "stopped" and self.track is None:
            self.title.set(self.name_of(chosen) if chosen is not None else "Select a track")
        elif self.state == "loading":
            self.title.set("Loading…")
        has_tracks = bool(self.tracks())
        uistate.set_enabled(self.play_button, self.state in ("playing", "paused") or (chosen is not None and self.state != "loading"))
        uistate.set_enabled(self.stop_button, self.state != "stopped")
        uistate.set_enabled(self.previous_button, has_tracks)
        uistate.set_enabled(self.next_button, has_tracks)

    def name_of(self, asset_id):
        return self.master_name(asset_id) if hasattr(self, "master_name") else str(asset_id)

    def shutdown(self):
        self.token += 1
        self.mci.close()
        self.folder.cleanup()
