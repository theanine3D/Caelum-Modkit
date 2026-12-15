"""File > Console Log…: the Modkit's own log, for debugging problems on a user's machine.

install() (gui.launch, before the main window) starts the log: a Python logging handler keeps the last 20,000 lines
in memory, and the Modkit's warnings, errors and uncaught exceptions are recorded from the start:
  * exceptions in Tk callbacks (menu items, buttons, timers), in threads and at top level, with their tracebacks;
  * Python warnings, and whatever the code prints to stdout / stderr;
  * every message box (title, text, answer) and file dialog (title, chosen path);
  * subprocesses started (command line).
While a Console Log window is open the log is verbose: every menu item and button pressed, every status bar message,
the worker events the main window handles, Build Modpack's steps and more (callers use debug()). The window shows new
lines as they come, also while it is in the background, and can copy or save the log.
"""
import collections
import logging
import os
import platform
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk

LOGGER = logging.getLogger("caelum_modkit")
MAX_LINES = 20000
_lines = collections.deque(maxlen=MAX_LINES)   # (serial, text)
_lock = threading.Lock()
_serial = 0
_installed = False
_windows = []


class _Buffer(logging.Handler):
    def emit(self, record):
        global _serial
        try:
            text = self.format(record)
        except Exception:
            text = f"{record.levelname} {record.getMessage()}"
        with _lock:
            for line in text.splitlines() or [""]:
                _serial += 1
                _lines.append((_serial, line))


def debug(message, *args):
    """A verbose line (kept only while a Console Log window is open)."""
    LOGGER.debug(message, *args)


def info(message, *args):
    LOGGER.info(message, *args)


def warning(message, *args):
    LOGGER.warning(message, *args)


def error(message, *args, exc_info=False):
    LOGGER.error(message, *args, exc_info=exc_info)


def verbose():
    return LOGGER.isEnabledFor(logging.DEBUG)


def lines_after(serial):
    with _lock:
        return [(s, t) for s, t in _lines if s > serial]


def clear():
    with _lock:
        _lines.clear()


class _Tee:
    """sys.stdout / sys.stderr: written through to the original stream (if any) and logged line by line."""

    def __init__(self, original, level, name):
        self.original, self.level, self.name, self.partial = original, level, name, ""

    def write(self, text):
        if self.original is not None:
            try:
                self.original.write(text)
            except Exception:
                pass
        self.partial += str(text)
        while "\n" in self.partial:
            line, self.partial = self.partial.split("\n", 1)
            if line.strip():
                LOGGER.log(self.level, "%s: %s", self.name, line)
        return len(text)

    def flush(self):
        if self.original is not None:
            try:
                self.original.flush()
            except Exception:
                pass

    def isatty(self):
        return False

    def __getattr__(self, name):
        return getattr(self.original, name)


def _short(value, limit=400):
    text = str(value)
    return text if len(text) <= limit else text[:limit] + f"… ({len(text)} characters)"


def _wrap_dialogs():
    from tkinter import messagebox, filedialog
    levels = {"showerror": logging.ERROR, "showwarning": logging.WARNING}
    for name in ("showinfo", "showwarning", "showerror", "askquestion", "askokcancel", "askyesno", "askyesnocancel",
                 "askretrycancel"):
        original = getattr(messagebox, name, None)
        if original is None or getattr(original, "_console_log", False):
            continue

        def wrapper(title=None, message=None, *args, _original=original, _name=name, **options):
            LOGGER.log(levels.get(_name, logging.INFO), "Message box %s: %s | %s", _name, _short(title), _short(message))
            answer = _original(title, message, *args, **options)
            if _name.startswith("ask"):
                LOGGER.info("Message box answer: %r", answer)
            return answer
        wrapper._console_log = True
        setattr(messagebox, name, wrapper)
    for name in ("askopenfilename", "askopenfilenames", "asksaveasfilename", "askdirectory", "askopenfile",
                 "asksaveasfile"):
        original = getattr(filedialog, name, None)
        if original is None or getattr(original, "_console_log", False):
            continue

        def wrapper(*args, _original=original, _name=name, **options):
            shown = {k: v for k, v in options.items() if k in ("title", "initialdir", "initialfile", "defaultextension")}
            LOGGER.info("File dialog %s %s", _name, shown)
            try:
                chosen = _original(*args, **options)
            except Exception:
                LOGGER.error("File dialog %s failed", _name, exc_info=True)
                raise
            LOGGER.info("File dialog %s returned %r", _name, getattr(chosen, "name", chosen) or "(cancelled)")
            return chosen
        wrapper._console_log = True
        setattr(filedialog, name, wrapper)


def _wrap_commands():
    """Menu items and buttons: log each press (verbose) and any exception it raises (always)."""
    def logged(command, kind, label):
        if not callable(command) or getattr(command, "_console_log", False):
            return command

        def run(*args, **kwargs):
            LOGGER.debug("%s: %s", kind, label)
            return command(*args, **kwargs)
        run._console_log = True
        return run

    original_add = tk.Menu.add_command

    def add_command(self, cnf=None, **kw):
        if cnf and "command" in cnf:
            cnf = dict(cnf);cnf["command"] = logged(cnf["command"], "Menu", cnf.get("label", "?"))
        if "command" in kw:
            kw["command"] = logged(kw["command"], "Menu", kw.get("label", "?"))
        return original_add(self, cnf or {}, **kw)
    tk.Menu.add_command = add_command
    for cls in (ttk.Button, tk.Button):
        original_init = cls.__init__

        def init(self, master=None, cnf=None, _original=original_init, **kw):
            if "command" in kw:
                kw["command"] = logged(kw["command"], "Button", kw.get("text", "?"))
            if cnf is None:
                return _original(self, master, **kw)
            return _original(self, master, cnf, **kw)
        cls.__init__ = init


def _wrap_exceptions():
    original_report = tk.Tk.report_callback_exception

    def report(self, exc, value, tb):
        LOGGER.error("Exception in a Tk callback (menu item, button or timer):\n%s",
                     "".join(traceback.format_exception(exc, value, tb)).rstrip())
        return original_report(self, exc, value, tb)
    tk.Tk.report_callback_exception = report
    original_hook = sys.excepthook

    def hook(exc, value, tb):
        LOGGER.error("Uncaught exception:\n%s", "".join(traceback.format_exception(exc, value, tb)).rstrip())
        original_hook(exc, value, tb)
    sys.excepthook = hook
    original_thread_hook = threading.excepthook

    def thread_hook(args):
        LOGGER.error("Uncaught exception in thread %s:\n%s", getattr(args.thread, "name", "?"),
                     "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)).rstrip())
        original_thread_hook(args)
    threading.excepthook = thread_hook


def _wrap_subprocess():
    import subprocess
    original_init = subprocess.Popen.__init__

    def init(self, args, *rest, **kw):
        LOGGER.debug("Subprocess: %s (cwd %s)", _short(args), kw.get("cwd"))
        return original_init(self, args, *rest, **kw)
    subprocess.Popen.__init__ = init


def install():
    """Start the log (once): the in-memory handler, the stream tees and the hooks listed in the module text."""
    global _installed
    if _installed:
        return
    _installed = True
    handler = _Buffer()
    handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s [%(threadName)s] %(message)s",
                                           "%H:%M:%S"))
    LOGGER.addHandler(handler)
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    logging.captureWarnings(True)
    warnings_logger = logging.getLogger("py.warnings")
    warnings_logger.addHandler(handler)
    sys.stdout = _Tee(sys.stdout, logging.INFO, "stdout")
    sys.stderr = _Tee(sys.stderr, logging.WARNING, "stderr")
    _wrap_exceptions()
    _wrap_dialogs()
    _wrap_commands()
    _wrap_subprocess()
    try:
        from . import VERSION
    except Exception:
        VERSION = "?"
    LOGGER.info("Caelum Modkit %s · Python %s · Tk %s · %s · %s", VERSION, platform.python_version(), tk.TkVersion,
                platform.platform(), "frozen" if getattr(sys, "frozen", False) else sys.executable)
    LOGGER.info("Working folder %s · display %s", os.getcwd(), os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or "-")


def _set_verbose():
    LOGGER.setLevel(logging.DEBUG if any(w.verbose.get() for w in _windows if w.window.winfo_exists()) else logging.INFO)


class ConsoleWindow:
    POLL_MS = 200

    def __init__(self, root):
        install()
        self.window = window = tk.Toplevel(root)
        window.title("Console Log")
        window.geometry("900x480")
        top = ttk.Frame(window, padding=(8, 8, 8, 0));top.pack(fill="x")
        ttk.Label(top, text="Everything the Modkit does is logged here while this window is open (also in the "
                            "background). Warnings and errors are kept from the start.", wraplength=860,
                  justify="left").pack(anchor="w")
        body = ttk.Frame(window, padding=8);body.pack(fill="both", expand=True)
        self.text = tk.Text(body, wrap="none", font="TkFixedFont", height=20, undo=False)
        scroll_y = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        scroll_x = ttk.Scrollbar(body, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        self.text.grid(row=0, column=0, sticky="nsew");scroll_y.grid(row=0, column=1, sticky="ns")
        scroll_x.grid(row=1, column=0, sticky="ew")
        body.rowconfigure(0, weight=1);body.columnconfigure(0, weight=1)
        for level, colour in (("WARNING", "#b36b00"), ("ERROR", "#c02020")):
            self.text.tag_configure(level, foreground=colour)
        bar = ttk.Frame(window, padding=(8, 0, 8, 8));bar.pack(fill="x")
        self.verbose = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Verbose (every operation)", variable=self.verbose, command=_set_verbose).pack(side="left")
        ttk.Button(bar, text="Close", command=self.close).pack(side="right")
        ttk.Button(bar, text="Save Log…", command=self.save).pack(side="right", padx=(0, 6))
        ttk.Button(bar, text="Copy All", command=self.copy).pack(side="right", padx=(0, 6))
        ttk.Button(bar, text="Clear", command=self.clear).pack(side="right", padx=(0, 6))
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.serial = 0
        _windows.append(self)
        _set_verbose()
        LOGGER.info("Console Log opened (verbose logging on)")
        self.poll()

    def poll(self):
        if not self.window.winfo_exists():
            return
        new = lines_after(self.serial)
        if new:
            at_end = self.text.yview()[1] >= 0.999
            self.text.configure(state="normal")
            for serial, line in new:
                tag = "ERROR" if " ERROR " in line[:24] else "WARNING" if " WARNING " in line[:24] else ""
                self.text.insert("end", line + "\n", tag)
            self.serial = new[-1][0]
            excess = int(self.text.index("end-1c").split(".")[0]) - MAX_LINES
            if excess > 0:
                self.text.delete("1.0", f"{excess + 1}.0")
            self.text.configure(state="disabled")
            if at_end:
                self.text.see("end")
        self.window.after(self.POLL_MS, self.poll)

    def all_text(self):
        return "\n".join(t for _, t in lines_after(0)) + "\n"

    def copy(self):
        self.window.clipboard_clear();self.window.clipboard_append(self.all_text())

    def save(self):
        from tkinter import filedialog, messagebox
        path = filedialog.asksaveasfilename(parent=self.window, title="Save the console log", defaultextension=".txt",
                                            initialfile=time.strftime("modkit-log-%Y%m%d-%H%M%S.txt"),
                                            filetypes=[("Text", "*.txt")])
        if path:
            try:
                with open(path, "w", encoding="utf-8") as output:
                    output.write(self.all_text())
            except OSError as failure:
                messagebox.showerror("Save Log", str(failure), parent=self.window)

    def clear(self):
        clear()
        self.text.configure(state="normal");self.text.delete("1.0", "end");self.text.configure(state="disabled")

    def close(self):
        LOGGER.info("Console Log closed")
        if self in _windows:
            _windows.remove(self)
        self.window.destroy()
        _set_verbose()
