"""Orthographic orbit/pan preview with native GPU and Tk/PIL fallback renderers, and a first-person fly mode for
whole scenes (Scenes tab): click the view, then WASD and the mouse move and look as in a game or a level editor."""
from __future__ import annotations

import math
import os
import sys
import time
from types import SimpleNamespace
import tkinter as tk


def gpu_readback():
    """True where the native view's frames are read back and drawn on the Tk canvas instead of shown in their own
    X child window: WSLg (Xwayland under Windows), where a GL child window's frames never reach the screen although
    it draws and receives input (temp/wsl_preview_1214/gpu_log.txt). CAELUM_MODKIT_GPU_READBACK=1 / 0 forces it."""
    forced = os.environ.get("CAELUM_MODKIT_GPU_READBACK")
    if forced in ("0", "1"):
        return forced == "1"
    if not sys.platform.startswith("linux") or not os.environ.get("WAYLAND_DISPLAY"):
        return False
    try:
        with open("/proc/sys/kernel/osrelease", encoding="utf-8") as release:
            return "microsoft" in release.read().lower()
    except OSError:
        return False


class OrbitView(tk.Canvas):
    """GPU geometry stays uploaded during orbit, pan and zoom. The software fallback
    draws textured faces back to front and uses flat polygons while dragging."""
    TEXTURE_SIZE = 128   # textures are shrunk to at most this before tiling, to keep per-face warps cheap
    TILES = 4            # UVs may run past 1 (repeat); faces spanning up to this many repeats sample a tiled copy
    TITLE = "3D preview · Drag: orbit · Middle drag: pan · Wheel: zoom"
    FLY_TITLE = "3D preview · Click: fly through the scene (WASD move, mouse look, Q/E down/up, Shift fast, wheel speed, Esc release)"
    FLY_KEYS = {"w": "forward", "s": "back", "a": "left", "d": "right", "e": "up", "q": "down"}
    FLY_FOV = 1.2                # vertical field of view in fly mode (radians, about 69 degrees)
    FLY_NEAR = 1.0               # near plane, game units in front of the eye
    FLY_SPEED = 0.4              # geometry spreads per second at speed 1 (fly_unit); Shift is four times faster
    FLY_LOOK = 0.0035            # radians per pixel of mouse movement

    def __init__(self, parent):
        super().__init__(parent, background="#15202d", highlightthickness=0, height=260)
        self.vertices, self.faces = [], []
        self.face_textures, self.uvs, self.tiled = [], [], {}
        self.yaw, self.pitch, self.zoom = 0.5, -0.25, 1
        self.drag = None
        self.drag_mode = "orbit"
        self.pan_x = self.pan_y = 0.0
        self.target, self.clip = (0.0, 0.0, 0.0), 0.0   # camera centre and near clip, normalised units (focus)
        self.fov, self.distance = 0.0, 1.0   # fov > 0: perspective, the eye distance / zoom from the target (focus)
        self.zoom_max = 8
        self.center, self.scale = (0.0, 0.0, 0.0), 1.0
        self.face_wraps = []
        self.pending = None
        self.pending_textured = True
        self.photo = None
        self.cull = True
        self.gpu = None
        self.gpu_error = None
        self.gpu_poll = None
        self.gpu_mesh = None
        self.gpu_vertices = None
        # Motion playback (mesh "animation", gui.preview's animation picker): frame 0's faces, UVs and textures with
        # each sampled frame's vertices (flat float arrays), played at the game's 30 motion frames a second.
        self.animation = None
        self.anim_timer = None
        # Text a bar on top of the view would cover (gui: the BML model picker at the top, the motion picker at the
        # bottom): not drawn while that bar is shown.
        self.hide_title = False
        self.hide_stats = False
        self.anim_start = 0.0
        self.anim_paused_at = None    # motion frame shown while paused, or None while playing
        self.anim_listener = None     # called with (frame, frames) whenever a new frame is shown
        # Fly mode (set_fly_mode: the Scenes tab): a click captures the mouse and keyboard; the eye is a point in
        # normalised model space and the camera looks along yaw / pitch from it.
        self.fly_mode = False
        self.flying = False
        self.fly_eye = None
        self.fly_speed = 1.0
        self.fly_unit = 0.25
        self.fly_keys = set()
        self.fly_release = {}
        self.fly_timer = None
        self.fly_last = 0.0
        self.fly_capture = True
        self.fly_started = 0.0
        self.bind("<KeyPress>", self.fly_key_down)
        self.bind("<KeyRelease>", self.fly_key_up)
        self.bind("<FocusOut>", lambda _: self.stop_fly() if self.flying and time.monotonic() - self.fly_started > 0.3 else None)
        self.bind("<Configure>", lambda _: self.schedule())
        self.bind("<ButtonPress-1>", lambda e: self.begin_drag(e, "orbit"))
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<B1-Motion>", self.motion)
        self.bind("<ButtonPress-2>", lambda e: self.begin_drag(e, "pan"))
        self.bind("<ButtonRelease-2>", self.release)
        self.bind("<B2-Motion>", self.motion)
        self.bind("<MouseWheel>", self.wheel)
        self.bind("<Button-4>", lambda e: self.wheel(e, 1))    # X11 wheel
        self.bind("<Button-5>", lambda e: self.wheel(e, -1))
        self.bind("<Destroy>", self.destroy_pending, add="+")
        self.bind("<Destroy>", self.close_gpu, add="+")
        self.bind("<Map>", lambda _: self.schedule())
        self.bind("<Visibility>", lambda _: self.schedule())

    def close_gpu(self, event=None):
        if event is not None and event.widget is not self:
            return
        if self.gpu_poll is not None:
            self.after_cancel(self.gpu_poll);self.gpu_poll = None
        if self.gpu:
            self.gpu.close();self.gpu = None
        self.gpu_mesh = self.gpu_vertices = None

    def input_allowed(self):
        """False while another window (a dialog, an open dropdown list or menu) holds the grab. Asks Tk for the path:
        grab_current() raises KeyError for a ttk dropdown's popdown window, which tkinter has no widget for."""
        current = str(self.tk.call("grab", "current", self._w) or "")
        return current in ("", str(self), str(self.winfo_toplevel()))

    def poll_gpu(self):
        self.gpu_poll = None
        if not self.gpu:
            return
        try:
            self.read_gpu_input()
        finally:   # one failed round must not end the view's input and repaints for good
            if self.gpu:
                self.gpu_poll = self.after(8,self.poll_gpu)

    def read_gpu_input(self):
        allowed = self.input_allowed()
        self.gpu.allow_input(allowed)
        if not allowed:self.drag = None
        events = self.gpu.inputs()
        for kind,x,y,delta in events:
            if not allowed:
                break   # (a repaint request still redraws below)
            if self.fly_mode:   # fly mode: a click captures, the wheel sets the speed, nothing drags
                if kind == 1 and not self.flying:self.start_fly()
                elif kind == 4:self.wheel(SimpleNamespace(delta=delta))
                continue
            if kind in (1,6):self.begin_drag(SimpleNamespace(x=x,y=y), "pan" if kind==6 else "orbit")
            elif kind == 2:self.motion(SimpleNamespace(x=x,y=y))
            elif kind == 3:self.release(None)
            elif kind == 4:self.wheel(SimpleNamespace(delta=delta))
        if events and self.vertices:
            self.destroy_pending();self.redraw()

    def begin_drag(self, event, mode):
        if self.fly_mode:
            if not self.flying and mode == "orbit":self.start_fly()
            return
        self.drag = (event.x, event.y)
        self.drag_mode = mode

    def motion(self, event):
        if self.drag:
            dx, dy = event.x-self.drag[0], event.y-self.drag[1]
            if self.drag_mode == "pan":
                # Camera-plane units keep pointer movement exact at any zoom.
                height = self.winfo_height() - (52 if self.gpu else 0)
                scale = max(1.0, min(self.winfo_width(), height) * 0.8 * self.zoom)
                if self.fov:   # perspective: pixels per unit at the target's distance
                    scale = max(1.0, height / (2 * math.tan(self.fov / 2) * self.distance / self.zoom))
                self.pan_x += dx / scale
                self.pan_y += dy / scale
            else:
                self.yaw += dx * 0.009
                self.pitch = max(-1.5, min(1.5, self.pitch + dy * 0.009))
            self.drag = event.x, event.y
            self.schedule(textured=False)

    def release(self, _event):
        button = getattr(_event, "num", None)
        if button in (1,2) and button != (2 if self.drag_mode == "pan" else 1):
            return
        self.drag = None
        self.schedule()

    def wheel(self, event, direction=None):
        up = direction > 0 if direction is not None else event.delta > 0
        if self.fly_mode:   # fly mode: the wheel sets the flying speed
            self.fly_speed = max(0.05, min(20.0, self.fly_speed * (1.25 if up else 0.8)))
            self.schedule()
            return
        self.zoom = max(0.15, min(self.zoom_max, self.zoom * (1.12 if up else 1 / 1.12)))
        self.schedule(delay=150)

    def schedule(self, textured=True, delay=None):
        # Coalesce updates into the next frame, without postponing that frame.
        # Debouncing every mouse event starved rendering during continuous drags.
        self.pending_textured = textured
        if self.pending is None:
            if delay is None:
                delay = 16 if self.gpu else 30
            self.pending = self.after(delay, self.draw_pending)

    def draw_pending(self):
        self.pending = None
        self.redraw(self.pending_textured and self.drag is None)

    def destroy_pending(self, event=None):
        if event is not None and event.widget is not self:
            return
        if event is not None:
            self.stop_animation()
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None

    def normalise(self, vertices):
        """Centre the model on its bounding box and scale its largest extent to 1; the zoom limit grows with the model
        so a large scene can be zoomed to about 20 game units across (ground level)."""
        lo = [min(v[i] for v in vertices) for i in range(3)]
        hi = [max(v[i] for v in vertices) for i in range(3)]
        self.center = tuple((a + b) / 2 for a, b in zip(lo, hi))
        self.scale = max(max(b - a for a, b in zip(lo, hi)), 0.001)
        self.zoom_max = max(8.0, self.scale / 20.0)
        return [tuple((v[i] - self.center[i]) / self.scale for i in range(3)) for v in vertices]

    def apply_focus(self, focus):
        """focus: None (whole model) or {'target': model-space point, 'width': game units across the view,
        'clip': game units kept in front of the target, 'pitch', 'yaw', 'fov': vertical field of view in radians for a
        perspective camera (0 or absent: orthographic)} (the scene's spawn area)."""
        self.pan_x = self.pan_y = 0.0
        self.fov, self.distance = 0.0, 1.0
        if not focus:
            self.target, self.clip, self.zoom = (0.0, 0.0, 0.0), 0.0, 1
            return
        self.target = tuple((focus['target'][i] - self.center[i]) / self.scale for i in range(3))
        self.clip = focus.get('clip', 0) / self.scale
        if focus.get('fov'):
            # Perspective: the eye stands far enough back that `width` game units fill the view's height at the target.
            self.fov = float(focus['fov'])
            self.distance = max(focus.get('width', 150), 1) / self.scale / (2 * math.tan(self.fov / 2))
            self.zoom = 1
            self.pitch = focus.get('pitch', self.pitch);self.yaw = focus.get('yaw', self.yaw)
            return
        # The view's shorter side spans 1 / (0.8 * zoom) normalised units (redraw / mk_gpu_draw).
        self.zoom = max(0.15, min(self.zoom_max, self.scale / (0.8 * max(focus.get('width', 150), 1))))
        self.pitch = focus.get('pitch', self.pitch);self.yaw = focus.get('yaw', self.yaw)

    # ---- fly mode (Scenes tab) ----
    def set_fly_mode(self, enabled):
        """Scenes tab: a click flies through the scene instead of orbiting it; other tabs orbit."""
        enabled = bool(enabled)
        if enabled == self.fly_mode:
            return
        self.stop_fly()
        self.fly_mode = enabled
        self.schedule()

    def fly_vectors(self):
        """(forward, right) unit vectors in model space for the current yaw / pitch (the GPU modelview
        Rx(pitch) Ry(yaw), inverted: forward is the view's -z, right its +x)."""
        sy, cy, sp, cp = math.sin(self.yaw), math.cos(self.yaw), math.sin(self.pitch), math.cos(self.pitch)
        return (sy * cp, -sp, -cy * cp), (cy, 0.0, sy)

    def fly_camera(self):
        """Camera parameters for the eye at fly_eye: a perspective camera whose target sits just ahead of the eye,
        with the near plane FLY_NEAR game units away."""
        near = self.FLY_NEAR / max(self.scale, 1e-6)
        ahead = near * 4
        forward, _ = self.fly_vectors()
        self.target = tuple(self.fly_eye[i] + forward[i] * ahead for i in range(3))
        self.fov, self.distance, self.zoom, self.clip = self.FLY_FOV, ahead, 1, ahead - near
        self.pan_x = self.pan_y = 0.0

    def start_fly(self, capture=True):
        """Enter fly mode at the current view: the eye where the camera stands now. capture: take the mouse (hidden,
        kept in the view) and the keyboard; tests pass False and feed fly_look / keys themselves."""
        if not self.vertices or self.flying:
            return
        forward, _ = self.fly_vectors()
        if self.fly_eye is None and self.fov:   # a perspective view (spawn area): fly on from its eye
            back = self.distance / max(self.zoom, 1e-4)
            self.fly_eye = tuple(self.target[i] - forward[i] * back for i in range(3))
        elif self.fly_eye is None:
            # The whole-model view: a scene's bounding box is mostly sky dome, so start where the geometry is - the
            # median of x and z, a little above the lower floor (30th percentile of y), looking level.
            xs, ys, zs = (sorted(v[i] for v in self.vertices) for i in range(3))
            k = len(xs) // 2
            # Speed unit: the spread of the geometry (interquartile range), not the bounding box with its sky.
            self.fly_unit = max(xs[k * 3 // 2] - xs[k // 2], zs[k * 3 // 2] - zs[k // 2], 1e-3)
            self.fly_eye = (xs[k], ys[int(len(ys) * 0.3)] + 12.0 / max(self.scale, 1e-6), zs[k])
            self.pitch = 0.0
        self.flying, self.fly_capture, self.drag = True, capture, None
        self.fly_keys.clear();self.fly_started = time.monotonic();self.fly_last = self.fly_started
        self.fly_camera()
        if capture:
            self.focus_force()   # the user clicked the view: its keys go here while flying
            self.configure(cursor="none")
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.user32.ShowCursor(False)   # also over the native GPU child window
                self.fly_clip_cursor(True)
            self.fly_center_pointer()
            self.fly_timer = self.after(16, self.fly_tick)
        self.redraw(False)

    def stop_fly(self, _event=None):
        """Release the mouse and keyboard; the camera stays where it is (a click flies on from there)."""
        if not self.flying:
            return
        self.flying = False
        self.fly_keys.clear()
        for job in self.fly_release.values():
            self.after_cancel(job)
        self.fly_release.clear()
        if self.fly_timer is not None:
            self.after_cancel(self.fly_timer);self.fly_timer = None
        if self.fly_capture:
            self.configure(cursor="")
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.user32.ShowCursor(True)
                self.fly_clip_cursor(False)
        self.schedule()

    def fly_clip_cursor(self, on):
        """Windows: keep the pointer inside the view while flying (ClipCursor), so a fast turn cannot click elsewhere."""
        import ctypes
        from ctypes import wintypes
        if not on:
            ctypes.windll.user32.ClipCursor(None);return
        x, y = self.winfo_rootx(), self.winfo_rooty()
        rect = wintypes.RECT(x, y, x + self.winfo_width(), y + self.winfo_height())
        ctypes.windll.user32.ClipCursor(ctypes.byref(rect))

    def fly_center_pointer(self):
        self.event_generate("<Motion>", warp=True, x=self.winfo_width() // 2, y=self.winfo_height() // 2)

    def fly_look(self, dx, dy):
        """Turn by a mouse movement of (dx, dy) pixels: right turns right, down looks down."""
        self.yaw += dx * self.FLY_LOOK
        self.pitch = max(-1.55, min(1.55, self.pitch + dy * self.FLY_LOOK))

    def fly_move(self, dt, keys=None, fast=False):
        """Move the eye for dt seconds with the held keys (forward / back / left / right / up / down)."""
        keys = self.fly_keys if keys is None else keys
        forward, right = self.fly_vectors()
        step = self.FLY_SPEED * self.fly_unit * self.fly_speed * (4 if fast else 1) * dt
        move = [0.0, 0.0, 0.0]
        for key, axis, sign in (("forward", forward, 1), ("back", forward, -1), ("right", right, 1), ("left", right, -1),
                                ("up", (0.0, 1.0, 0.0), 1), ("down", (0.0, 1.0, 0.0), -1)):
            if key in keys:
                move = [move[i] + axis[i] * sign for i in range(3)]
        length = math.sqrt(sum(m * m for m in move))
        if length:
            self.fly_eye = tuple(self.fly_eye[i] + move[i] / length * step for i in range(3))
        return bool(length)

    def fly_tick(self):
        """One frame of flying: the mouse movement since the last frame (the pointer goes back to the centre), the
        held keys, a redraw."""
        self.fly_timer = None
        if not self.flying:
            return
        now = time.monotonic();dt = min(0.1, now - self.fly_last);self.fly_last = now
        try:
            px, py = self.winfo_pointerxy()
            cx, cy = self.winfo_rootx() + self.winfo_width() // 2, self.winfo_rooty() + self.winfo_height() // 2
        except tk.TclError:
            self.stop_fly();return
        moved = (px, py) != (cx, cy)
        if moved:
            self.fly_look(px - cx, py - cy)
            self.fly_center_pointer()
        if self.fly_move(dt, fast="shift" in self.fly_keys) or moved:
            self.fly_camera()
            self.redraw(self.gpu is not None)
            self.fly_still = 0
        elif self.gpu is None:   # software view: flat while moving, textured once it holds still
            self.fly_still = getattr(self, "fly_still", 0) + 1
            if self.fly_still == 12:self.redraw(True)
        self.fly_timer = self.after(16, self.fly_tick)

    def fly_key_down(self, event):
        if not self.flying:
            return None
        key = (event.keysym or "").lower()
        if key == "escape":
            self.stop_fly();return "break"
        name = "shift" if key.startswith("shift") else self.FLY_KEYS.get(key)
        if name:
            job = self.fly_release.pop(name, None)
            if job is not None:self.after_cancel(job)   # X11 auto-repeat: a release and a press in a row
            self.fly_keys.add(name)
        return "break"   # no Modkit shortcut (+, -, Ctrl+Z ...) while flying

    def fly_key_up(self, event):
        if not self.flying:
            return None
        key = (event.keysym or "").lower()
        name = "shift" if key.startswith("shift") else self.FLY_KEYS.get(key)
        if name and name not in self.fly_release:
            self.fly_release[name] = self.after(30, lambda: (self.fly_keys.discard(name), self.fly_release.pop(name, None)))
        return "break"

    def load(self, mesh, focus=None):
        """mesh: vertices, faces, and optionally face_textures, uvs (three per face), face_wraps ((S, T) per face) and
        textures {index: PIL image}. focus: start the camera there (apply_focus) instead of on the whole model.
        mesh "animation" {'frames': [array('f') of x, y, z per vertex], 'motion_frames', 'step'}: played in a loop
        (frame 0 is the mesh itself); the camera stays where it is between frames."""
        self.stop_animation()
        self.destroy_pending()
        self.stop_fly()
        self.fly_eye = None
        self.drag = None
        self.pan_x = self.pan_y = 0.0
        self.source_mesh = mesh
        self.placeholder = mesh.get("placeholder") if isinstance(mesh, dict) else None
        vertices = mesh.get("vertices", [])
        self.faces = mesh.get("faces", [])
        self.face_textures = mesh.get("face_textures") or [None] * len(self.faces)
        self.uvs = mesh.get("uvs") or [None] * len(self.faces)
        self.face_wraps = mesh.get("face_wraps") or [(1, 1)] * len(self.faces)
        # How the game blends each face: (GX source, destination factor) or None (model_export.preview_mesh)
        self.face_blend = mesh.get("face_blend") or [None] * len(self.faces)
        # Culling as the GX default unless the mesh says it is drawn double-sided (see character_catalog.npc_mesh).
        self.cull = mesh.get("cull", True)
        self.tiled, self.average, self.tiled_wrap = {}, {}, {}
        if vertices and not self.gpu_error and os.environ.get('CAELUM_MODKIT_SOFTWARE_VIEWPORT') != '1':
            try:
                from .gpu_view import GpuView
                if self.gpu is None:
                    # Linux: the native view makes an X child window of this canvas on its own X connection; Tk may
                    # not have sent the canvas window to the server yet (a preview before the first redraw, as in the
                    # tests) and X then refuses the child with BadWindow, ending the program. winfo_id creates the
                    # canvas window (Tk_MakeWindowExist), then winfo_pointerxy, an XQueryPointer round trip, sends it.
                    window = self.winfo_id()
                    self.winfo_pointerxy()
                    self.gpu = GpuView(window)
                    # read-back mode: the child window stays unmapped, so the canvas gets the mouse (Tk bindings)
                    self.gpu_readback = gpu_readback()
                    if self.gpu_readback:
                        self.gpu.show(False)
                    self.gpu_poll = self.after(8,self.poll_gpu)
                if mesh.get('_preview_cache_key') is not None and self.gpu_mesh is mesh:
                    self.vertices = self.gpu_vertices
                    self.apply_focus(focus)
                    self.redraw()
                    self.start_animation(mesh)
                    return
                self.vertices = self.normalise(vertices)
                self.gpu.load(mesh,self.vertices)
                self.gpu_mesh,self.gpu_vertices = mesh,self.vertices
                self.gpu_textures = len(mesh.get('textures',{}))
                self.apply_focus(focus)
                self.redraw()
                self.start_animation(mesh)
                return
            except Exception as error:
                self.gpu_error = str(error)
                self.close_gpu()
        if self.gpu:
            self.gpu.show(False)
        if mesh.get("textures"):
            from PIL import Image
            for index, image in mesh["textures"].items():
                image = image.convert("RGBA")
                image.thumbnail((self.TEXTURE_SIZE, self.TEXTURE_SIZE))
                tiled = Image.new("RGBA", (image.width * self.TILES, image.height * self.TILES))
                for ty in range(self.TILES):
                    for tx in range(self.TILES):
                        tiled.paste(image, (tx * image.width, ty * image.height))
                self.tiled[index] = (tiled, image.width, image.height)
                self.average[index] = image.convert("RGB").resize((1, 1), Image.BOX).getpixel((0, 0))
        if vertices:
            self.vertices = self.normalise(vertices)
        else:
            self.vertices = []
        self.apply_focus(focus)
        self.redraw()
        self.start_animation(mesh)

    # ---- motion playback (animation picker) ----
    ANIM_FPS = 30.0      # motion frames a second (the game advances a creature's motion about one frame per 1/30 s)
    ANIM_TICK_MS = 50    # redraws a second: 20

    def start_animation(self, mesh):
        animation = mesh.get("animation") if isinstance(mesh, dict) else None
        if not animation or not animation.get("frames") or not self.vertices:
            return
        self.animation = animation
        self.anim_mesh = mesh
        self.anim_start = time.monotonic()
        self.anim_shown = None
        if self.anim_paused_at is not None:
            self.anim_paused_at = 0
        self.anim_timer = self.after(self.ANIM_TICK_MS, self.animation_tick)

    def stop_animation(self):
        if self.anim_timer is not None:
            self.after_cancel(self.anim_timer)
        self.anim_timer = None
        self.animation = None

    def motion_frame(self):
        """The motion frame to show now (0 .. motion_frames - 1)."""
        a = self.animation
        if self.anim_paused_at is not None:
            return self.anim_paused_at
        return int((time.monotonic() - self.anim_start) * self.ANIM_FPS) % max(1, a["motion_frames"])

    def set_paused(self, paused):
        """Pause on the frame shown now, or play on from it."""
        if self.animation is None:
            self.anim_paused_at = 0 if paused else None
            return
        if paused and self.anim_paused_at is None:
            self.anim_paused_at = self.motion_frame()
        elif not paused and self.anim_paused_at is not None:
            self.anim_start = time.monotonic() - self.anim_paused_at / self.ANIM_FPS
            self.anim_paused_at = None

    def step_frame(self, delta):
        """While paused: one sampled frame back or forward."""
        if self.animation is None or self.anim_paused_at is None:
            return
        step = self.animation.get("step", 1)
        self.anim_paused_at = (self.anim_paused_at + delta * step) % max(1, self.animation["motion_frames"])

    def animation_tick(self):
        self.anim_timer = None
        a = self.animation
        if a is None:
            return
        frame = self.motion_frame()
        sample = min(len(a["frames"]) - 1, frame // max(1, a.get("step", 1)))
        if sample != self.anim_shown and self.drag is None:
            flat = a["frames"][sample]
            cx, cy, cz = self.center
            s = self.scale
            self.vertices = [((flat[i] - cx) / s, (flat[i + 1] - cy) / s, (flat[i + 2] - cz) / s) for i in range(0, len(flat), 3)]
            self.anim_shown = sample
            try:
                if self.gpu and self.gpu_mesh is self.anim_mesh:
                    self.gpu.load(self.anim_mesh, self.vertices)
                    self.gpu_vertices = self.vertices
                self.redraw(not self.gpu)
            except Exception as error:   # keep the model shown; the motion stops
                self.gpu_error = str(error)
                self.animation = None
                return
            if self.anim_listener:
                self.anim_listener(sample * max(1, a.get("step", 1)), a["motion_frames"])
        self.anim_timer = self.after(self.ANIM_TICK_MS, self.animation_tick)

    def tiles(self, texture, wrap):
        """The texture tiled TILES x TILES as the game wraps it: repeat copies, mirror flips every other copy
        (so tile 0 is upright), clamp keeps only tile 0 and stretches its edge texels over the rest."""
        if wrap == (1, 1) or texture not in self.tiled:
            return self.tiled.get(texture)
        key = (texture, wrap)
        if key not in self.tiled_wrap:
            from PIL import Image
            tiled, tw, th = self.tiled[texture]
            image = tiled.crop((0, 0, tw, th))
            out = Image.new("RGBA", tiled.size)
            for ty in range(self.TILES):
                for tx in range(self.TILES):
                    tile = image
                    if wrap[0] == 2 and tx % 2:tile = tile.transpose(Image.FLIP_LEFT_RIGHT)
                    if wrap[1] == 2 and ty % 2:tile = tile.transpose(Image.FLIP_TOP_BOTTOM)
                    if wrap[0] == 0 and tx:tile = tile.crop((tw - 1, 0, tw, th)).resize((tw, th))
                    if wrap[1] == 0 and ty:tile = tile.crop((0, th - 1, tw, th)).resize((tw, th))
                    out.paste(tile, (tx * tw, ty * th))
            self.tiled_wrap[key] = (out, tw, th)
        return self.tiled_wrap[key]

    def blend_of(self, face):
        """'add' (additive glow: destination factor one), 'multiply' (source x destination colour) or None (the
        standard alpha blend, opaque, or a blend the software view does not draw) for the face."""
        blend = self.face_blend[face] if face < len(getattr(self, "face_blend", ())) else None
        if not blend:
            return None
        if blend[1] == 1 and blend[0] in (1, 4):
            return "add"
        if tuple(blend) in ((0, 2), (2, 0)):
            return "multiply"
        return None

    def tint(self, face):
        """The face's vertex colour (mean of its corners, RGB), or None when it has none (white)."""
        mesh = getattr(self, "source_mesh", None)
        colours = mesh.get("face_colours") if isinstance(mesh, dict) else None
        if not colours or len(colours) < face * 12 + 12:
            return None
        c = colours[face * 12:face * 12 + 12]
        mean = tuple((c[k] + c[k + 4] + c[k + 8]) // 3 for k in range(3))
        return None if mean == (255, 255, 255) else mean

    @staticmethod
    def tinted(colour, tint):
        return tuple(colour) if tint is None else tuple(a * b // 255 for a, b in zip(colour, tint))

    def warp(self, base, screen, face):
        """Paste the face's texture onto base between its three screen points. False if it has no usable texture."""
        from PIL import Image, ImageChops, ImageDraw
        texture, uv = self.face_textures[face], self.uvs[face]
        if texture not in self.tiled or not uv or None in uv:
            return False
        blend, tint = self.blend_of(face), self.tint(face)
        wrap = tuple(self.face_wraps[face]) if face < len(self.face_wraps) and self.face_wraps[face] else (1, 1)
        tiled, tw, th = self.tiles(texture, wrap)
        u0, v0 = math.floor(min(c[0] for c in uv)), math.floor(min(c[1] for c in uv))
        if wrap[0] == 2:u0 -= u0 % 2   # mirror: start on an upright copy
        if wrap[1] == 2:v0 -= v0 % 2
        if wrap[0] == 0:u0 = min(u0, 0)   # clamp: tile 0 is the image, later tiles its edge
        if wrap[1] == 0:v0 = min(v0, 0)
        src = [((c[0] - u0) * tw, (c[1] - v0) * th) for c in uv]
        if max(x for x, _ in src) > tiled.width or max(y for _, y in src) > tiled.height:
            # Repeats more often than the tiled copy holds (long walls, floors): the texture's average colour.
            if blend is None:
                ImageDraw.Draw(base).polygon(screen, fill=self.tinted(self.average[texture], tint))
            return True
        x0, y0 = max(int(min(x for x, _ in screen)), 0), max(int(min(y for _, y in screen)), 0)
        x1 = min(int(math.ceil(max(x for x, _ in screen))) + 1, base.width)
        y1 = min(int(math.ceil(max(y for _, y in screen))) + 1, base.height)
        if x1 <= x0 or y1 <= y0:
            return True
        if (x1 - x0) * (y1 - y0) <= 24:
            # A few pixels: one texel from the face's centre looks the same and skips the warp.
            r, g, b, a = tiled.getpixel((min(int(sum(x for x, _ in src) / 3), tiled.width - 1),
                                         min(int(sum(y for _, y in src) / 3), tiled.height - 1)))
            if a >= 128 and blend is None:
                ImageDraw.Draw(base).polygon(screen, fill=self.tinted((r, g, b), tint))
            return True
        (ax, ay), (bx, by), (cx, cy) = [(x - x0, y - y0) for x, y in screen]
        det = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if abs(det) < 1e-6:
            return True   # edge-on: nothing to draw
        # PIL's AFFINE maps each output pixel (x, y) to a source pixel: solve that map from the three corners.
        coeffs = []
        for k in range(2):
            s0, s1, s2 = src[0][k], src[1][k], src[2][k]
            a = ((s1 - s0) * (cy - ay) - (s2 - s0) * (by - ay)) / det
            b = ((s2 - s0) * (bx - ax) - (s1 - s0) * (cx - ax)) / det
            coeffs += [a, b, s0 - a * ax - b * ay]
        size = (x1 - x0, y1 - y0)
        patch = tiled.transform(size, Image.AFFINE, coeffs, resample=Image.BILINEAR)
        if tint is not None:   # texture x vertex colour, as the game draws it (one colour per face here)
            patch = ImageChops.multiply(patch, Image.new("RGBA", size, tint + (255,)))
        mask = Image.new("L", size, 0)
        ImageDraw.Draw(mask).polygon([(ax, ay), (bx, by), (cx, cy)], fill=255)
        if blend is not None:
            # The game's blend: additive adds the texture (times its alpha with the source-alpha factor), multiply
            # darkens what is behind by the texture colour; only inside the face.
            box = (x0, y0, x0 + size[0], y0 + size[1])
            behind, colour = base.crop(box), patch.convert("RGB")
            if blend == "add":
                weight = mask if self.face_blend[face][0] == 1 else ImageChops.multiply(mask, patch.getchannel("A"))
                base.paste(ImageChops.add(behind, ImageChops.multiply(colour, Image.merge("RGB", (weight,) * 3))), box)
            else:
                base.paste(ImageChops.multiply(behind, colour), box, mask)
            return True
        base.paste(patch.convert("RGB"), (x0, y0), ImageChops.multiply(mask, patch.getchannel("A")))
        return True

    def render(self, w, h, order, screen, points, textured=True):
        """The frame as a PIL image, every face drawn. Untextured (or, while dragging, all) faces are flat: the
        texture's average colour where it has one, else depth-shaded grey."""
        from PIL import Image, ImageDraw
        # Offline callers retain the software reference renderer even when the
        # interactive panel uses GPU resources instead of CPU texture tiles.
        if textured and not self.tiled and self.gpu and self.source_mesh.get('textures'):
            for index,image in self.source_mesh['textures'].items():
                image=image.convert('RGBA');image.thumbnail((self.TEXTURE_SIZE,self.TEXTURE_SIZE))
                tiled=Image.new('RGBA',(image.width*self.TILES,image.height*self.TILES))
                for ty in range(self.TILES):
                    for tx in range(self.TILES):tiled.paste(image,(tx*image.width,ty*image.height))
                self.tiled[index]=(tiled,image.width,image.height)
                self.average[index]=image.convert('RGB').resize((1,1),Image.BOX).getpixel((0,0))
        base = Image.new("RGB", (w, h), "#15202d")
        draw = ImageDraw.Draw(base)
        for f in order:
            corners = [screen[i] for i in self.faces[f]]
            (ax, ay), (bx, by), (cx, cy) = corners
            if self.cull and (bx - ax) * (cy - ay) - (cx - ax) * (by - ay) > 0:
                continue  # back face, as the GameCube culls it; inward-facing sky domes stop hiding the stage
            if textured and self.warp(base, corners, f):
                continue
            if self.blend_of(f) is not None:
                continue   # a flat glow / multiply face would hide what is behind it
            colour = self.average.get(self.face_textures[f])
            if colour is None:
                depth = sum(points[i][2] for i in self.faces[f]) / 3
                grey = int(max(80, min(190, 135 + depth * 65)))
                colour = (grey, grey, grey)
            else:
                colour = self.tinted(colour, self.tint(f))
            draw.polygon(corners, fill=colour)
        return base

    def title_text(self):
        if self.flying:
            return f"Flying · WASD move · mouse look · Q/E down/up · Shift fast · wheel: speed ({self.fly_speed:.2g}) · Esc: release the mouse"
        return self.FLY_TITLE if self.fly_mode else self.TITLE

    def redraw(self, textured=True):
        self.pending = None
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if not self.vertices:
            self.create_text(15, 15, text=self.title_text(), anchor="nw", fill="#9fc0dc")
            self.create_text(w / 2, h / 2, text=getattr(self, "placeholder", None) or "Select a model, scene or character to preview it",
                             fill="#c0cddb", width=max(200, w - 40), justify="center")
            return
        if self.gpu:
            try:
                if w > 1 and h > 52:
                    if not getattr(self, "gpu_readback", False):
                        # Before drawing: X drops what is drawn into an unmapped window, and the view would keep the
                        # canvas text behind it ("Loading the preview…") until its next repaint.
                        self.gpu.show(True)
                    self.gpu.draw(w,h-52,self.yaw,self.pitch,self.zoom,self.pan_x,self.pan_y,self.target,self.clip,self.fov,self.distance)
                    if getattr(self, "gpu_readback", False):
                        from PIL import ImageTk
                        self.photo = ImageTk.PhotoImage(self.gpu.image())
                        self.create_image(0, 26, image=self.photo, anchor="nw")
                backend = 'GPU' if self.gpu.accelerated else 'Native OpenGL (software)'
                if not self.hide_title:
                    self.create_text(15,13,text=self.title_text() if self.fly_mode else self.TITLE+' · '+backend,anchor='w',fill='#9fc0dc')
                if not self.hide_stats:
                    self.create_text(w-12,h-13,text=f'{len(self.vertices):,} vertices · {len(self.faces):,} triangles · {self.gpu_textures} textures',anchor='e',fill='#c0cddb')
                return
            except Exception as error:
                self.gpu_error = str(error)
                self.close_gpu()
                self.create_text(15,15,text='GPU preview failed: '+self.gpu_error,anchor='nw',fill='#ef7272')
                return
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        def transform(v):
            x, y, z = v
            x, z = x * cy + z * sy, z * cy - x * sy
            return x, y * cp - z * sp, y * sp + z * cp
        tx, ty, tz = self.target
        points = [transform((v[0] - tx, v[1] - ty, v[2] - tz)) for v in self.vertices]
        scale = min(w, h) * 0.8 * self.zoom
        near = None
        if self.fov:
            # Perspective, as mk_gpu_draw: the eye `distance / zoom` in front of the target; faces reaching the near
            # plane are dropped (the GPU clips them).
            eye = self.distance / self.zoom;focal = (h / 2) / math.tan(self.fov / 2)
            near = max(eye - self.clip, eye * 0.01) if self.clip else eye * 0.01
            depth = [max(eye - z, 1e-6) for _, _, z in points]
            screen = [(w / 2 + (x + self.pan_x) * focal / d, h / 2 - (y - self.pan_y) * focal / d) for (x, y, _), d in zip(points, depth)]
        else:
            screen = [(w / 2 + (x+self.pan_x) * scale, h / 2 - (y-self.pan_y) * scale) for x, y, _ in points]
        use_textures = textured and bool(self.tiled)
        # Every face, always: sampling every Nth face of a big scene (map_cardlobby01n.rel: 14,200) left holes
        # everywhere. PIL fills flat triangles fast enough to draw them all even while dragging.
        order = sorted(range(len(self.faces)), key=lambda f: sum(points[i][2] for i in self.faces[f]))
        if near is not None:
            order = [f for f in order if min(depth[i] for i in self.faces[f]) > near]
        elif self.clip:
            # Orthographic with a clip: as the GPU near plane, drop what lies more than `clip` in front of the target.
            order = [f for f in order if min(points[i][2] for i in self.faces[f]) <= self.clip]
        if w > 1 and h > 1:
            from PIL import ImageTk
            self.photo = ImageTk.PhotoImage(self.render(w, h, order, screen, points, use_textures))
            self.create_image(0, 0, image=self.photo, anchor="nw")
        if not self.hide_title:
            self.create_text(15, 15, text=self.title_text(), anchor="nw", fill="#9fc0dc")
        for axis, color, label in (((0.25, 0, 0), "#ef7272", "X"), ((0, 0.25, 0), "#8bdf87", "Y"), ((0, 0, 0.25), "#78a7ff", "Z")):
            origin = (55, h - 55)
            x, y, _ = transform(axis)
            end = origin[0] + x * 100, origin[1] - y * 100
            self.create_line(*origin, *end, fill=color, width=2)
            self.create_text(end[0] + 6, end[1], text=label, fill=color)
        bound = sum(1 for t in self.face_textures if t in self.tiled)
        note = f"{len(self.tiled)} textures on {bound:,} triangles" if self.tiled else "no textures found"
        if self.gpu_error:
            note += ' · CPU fallback (GPU unavailable)'
        if self.tiled and not use_textures:
            note += " · release to texture"
        if not self.hide_stats:
            self.create_text(w - 12, h - 12, text=f"{len(self.vertices):,} vertices · {len(self.faces):,} triangles\n{note}",
                             anchor="se", fill="#c0cddb")
