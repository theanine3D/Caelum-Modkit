"""Keeps a window's buttons enabled only while they can do something."""
from tkinter import ttk

INTERVAL = 150


def buttons(window):
    found, stack = {}, [window]
    while stack:
        widget = stack.pop()
        stack.extend(widget.winfo_children())
        if isinstance(widget, ttk.Button):
            from .i18n import source   # rules name buttons by their English text, whatever language they show
            found[str(widget.cget("text"))] = widget
            found[source(str(widget.cget("text")))] = widget
    return found


def flow(frame, gap=8, pad=2):
    """Lay the frame's children out left to right, wrapping to a new row when the next one would pass the frame's
    width (a button row that fits any window width and interface language). The frame's height follows."""
    def layout(_=None):
        width = max(frame.winfo_width(), 1)
        x = y = row_height = 0
        for widget in frame.winfo_children():
            w, h = widget.winfo_reqwidth(), widget.winfo_reqheight()
            if x and x + w > width:
                x, y, row_height = 0, y + row_height + pad, 0
            widget.place(x=x, y=y)
            x += w + gap
            row_height = max(row_height, h)
        height = y + row_height
        if int(frame.cget("height") or 0) != height:
            frame.configure(height=height)
    frame.bind("<Configure>", layout, add="+")
    frame.after_idle(layout)
    return layout


def set_enabled(widget, enabled):
    if widget.instate(["disabled"]) == bool(enabled):
        widget.state(["!disabled" if enabled else "disabled"])


def project_rules(project):
    return {"Undo": lambda: project.can_undo, "Redo": lambda: project.can_redo, "Save Project": lambda: project.dirty}


def track(window, rules):
    """rules: {button text: predicate}. Checked now and on a timer until the window closes."""
    known = buttons(window)
    pairs = [(known[text], predicate) for text, predicate in rules.items()]

    def update():
        for widget, predicate in pairs:
            set_enabled(widget, predicate())

    def tick():
        if window.winfo_exists():
            update()
            pending[0] = window.after(INTERVAL, tick)

    def close(event):
        if event.widget is window and pending[0] is not None:
            window.after_cancel(pending[0]);pending[0] = None

    window.update_states = update
    update()
    pending = [window.after(INTERVAL, tick)]
    window.bind('<Destroy>',close,add='+')


def sync(window):
    """Apply state right after a selection, without waiting for the timer."""
    update = getattr(window, "update_states", None)
    if update:
        update()


def work_area(window):
    """(x, y, width, height) of the usable desktop in Tk units: the primary monitor without the taskbar on Windows
    (SPI_GETWORKAREA, in the same DPI-virtualized units Tk uses), the whole screen elsewhere."""
    import sys
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):
                if rect.right > rect.left and rect.bottom > rect.top:
                    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        except Exception:
            pass
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()


def center(window, width, height, minimum=(0, 0)):
    """Size a top-level window to fit the work area (title bar and borders included) and center it there."""
    left, top, area_w, area_h = work_area(window)
    border, title = 16, 40          # estimated window decorations until the frame exists
    width = max(minimum[0], min(width, area_w - border))
    height = max(minimum[1], min(height, area_h - border - title))
    x = left + max(0, (area_w - width - border) // 2)
    y = top + max(0, (area_h - height - border - title) // 2)
    window.geometry(f"{width}x{height}+{x}+{y}")
    return width, height, x, y


def tooltip(widget, text, delay=600):
    """A small hover tip (Tk has none built in): shown after `delay` ms, hidden on leave or click."""
    import tkinter as tk
    state = {"after": None, "tip": None}
    def hide(_=None):
        if state["after"]:
            widget.after_cancel(state["after"]); state["after"] = None
        if state["tip"] is not None:
            state["tip"].destroy(); state["tip"] = None
    def show():
        state["after"] = None
        try:
            if not widget.winfo_exists() or not widget.winfo_ismapped():
                return
            # Only while the pointer is really over the widget: a menubutton's open menu lies over the place the tip
            # appears, and a tip shown there flickered on and off over the menu items (Batch Export, 2026-11-23).
            over = widget.winfo_containing(*widget.winfo_pointerxy())
            if over is None or over.winfo_class() == "Menu" or not (over == widget or str(over).startswith(str(widget) + ".")):
                return
        except Exception:
            return
        tip = tk.Toplevel(widget); tip.withdraw(); tip.wm_overrideredirect(True)
        tk.Label(tip, text=text, background="#ffffe0", relief="solid", borderwidth=1, wraplength=360, justify="left",
                 padx=6, pady=3).pack()
        tip.update_idletasks()
        try:
            has_menu = bool(str(widget.cget("menu")))
        except Exception:
            has_menu = False
        # a menubutton's tip goes above it, clear of the menu that drops down below it
        y = widget.winfo_rooty() - tip.winfo_reqheight() - 4 if has_menu else widget.winfo_rooty() + widget.winfo_height() + 4
        tip.wm_geometry(f"+{widget.winfo_rootx() + 8}+{max(0, y)}"); tip.deiconify()
        state["tip"] = tip
    def enter(_=None):
        hide(); state["after"] = widget.after(delay, show)
    widget.bind("<Enter>", enter, add="+"); widget.bind("<Leave>", hide, add="+"); widget.bind("<ButtonPress>", hide, add="+")
    widget.bind("<Destroy>", hide, add="+")
    widget.tooltip_text = text
