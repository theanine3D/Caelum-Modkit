"""A frame whose content scrolls vertically when the window is too short for it (Windows and Linux).

scrolled(parent) -> (outer, inner): grid/pack `outer` where the frame goes and build the content in `inner`. The
scrollbar appears only while the content is taller than the space; the mouse wheel scrolls it while the pointer is
over it (MouseWheel on Windows, Button-4/5 on X11)."""
import tkinter as tk
from tkinter import ttk


def scrolled(parent, width=None):
    outer = ttk.Frame(parent)
    canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0)
    bar = ttk.Scrollbar(outer, orient='vertical', command=canvas.yview)
    inner = ttk.Frame(canvas)
    window = canvas.create_window((0, 0), window=inner, anchor='nw')
    canvas.configure(yscrollcommand=bar.set)
    canvas.grid(row=0, column=0, sticky='nsew')
    outer.rowconfigure(0, weight=1);outer.columnconfigure(0, weight=1)
    try:
        canvas.configure(background=ttk.Style().lookup('TFrame', 'background') or canvas.cget('background'))
    except tk.TclError:
        pass

    def layout(_=None):
        need_w, need_h = inner.winfo_reqwidth(), inner.winfo_reqheight()
        canvas.configure(width=width or need_w, scrollregion=(0, 0, need_w, need_h))
        canvas.itemconfigure(window, width=max(canvas.winfo_width(), need_w))
        if need_h > canvas.winfo_height() > 1:
            bar.grid(row=0, column=1, sticky='ns')
        else:
            bar.grid_remove();canvas.yview_moveto(0)

    def wheel(event):
        if not bar.winfo_ismapped():
            return
        step = -1 if getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0 else 1
        canvas.yview_scroll(step * 3, 'units')

    def bind_wheel(_=None):
        for sequence in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            canvas.bind_all(sequence, wheel)

    def unbind_wheel(_=None):
        for sequence in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            canvas.unbind_all(sequence)

    inner.bind('<Configure>', layout)
    canvas.bind('<Configure>', layout)
    outer.bind('<Enter>', bind_wheel)
    outer.bind('<Leave>', unbind_wheel)
    outer.canvas, outer.scrollbar, outer.layout = canvas, bar, layout
    return outer, inner


def add_scrollbars(widget, vertical=None):
    """Give a laid-out table/list a vertical and horizontal bar without changing its parent or public API.

    Keep the original pack/grid slot for a small holder and manage the existing widget inside it. Tk permits a
    geometry container below the widget's parent; raising the widget/bars keeps the later-created holder from
    covering them. Fixed scrollbar rows/columns reserve their space even when the table is wider than its pane.
    An existing vertical bar is reused, so each view has exactly one pair. Return the holder for layout checks.
    """
    if hasattr(widget, 'scroll_frame'):
        return widget.scroll_frame
    manager = widget.winfo_manager()
    if manager not in ('pack', 'grid'):
        raise ValueError('Lay out the table or list before adding scrollbars')
    options = getattr(widget, manager + '_info')()
    container = options.pop('in')
    following = None
    if manager == 'pack':
        siblings = container.pack_slaves()
        following = next((w for w in siblings[siblings.index(widget) + 1:] if w is not vertical), None)
    getattr(widget, manager + '_forget')()
    if vertical is not None:
        getattr(vertical, vertical.winfo_manager() + '_forget')()
    holder = ttk.Frame(container)
    if manager == 'pack' and following is not None:
        options['before'] = following
    getattr(holder, manager)(**options)
    holder.columnconfigure(0, weight=1);holder.rowconfigure(0, weight=1)
    widget.grid(in_=holder, row=0, column=0, sticky='nsew')
    if vertical is None:
        vertical = ttk.Scrollbar(holder, orient='vertical', command=widget.yview)
    vertical.grid(in_=holder, row=0, column=1, sticky='ns')
    horizontal = ttk.Scrollbar(holder, orient='horizontal', command=widget.xview)
    horizontal.grid(row=1, column=0, sticky='ew')
    widget.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    # Tk's window stacking, not Canvas.lift (= tag_raise, which raises a drawn item and needs a tag: on a Canvas it
    # raised TclError and the Dialogue editor could not open)
    tk.Misc.lift(widget);tk.Misc.lift(vertical)
    widget.scroll_frame, widget.vertical_scrollbar, widget.horizontal_scrollbar = holder, vertical, horizontal
    return holder
