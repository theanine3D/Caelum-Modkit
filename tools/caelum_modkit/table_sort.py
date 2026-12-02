"""Shared, view-only header sorting for asset and editor tables (Windows/Linux Tk)."""
from decimal import Decimal
import re
from tkinter import ttk

_NUMBER = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\Z")
_PARTS = re.compile(r"(\d+)")


def value_key(value):
    """Numeric values (including displayed thousands/decimals), then natural text.

    Missing values sort last in either direction; callers handle that partition.
    Tagged tokens keep mixed numeric/text cells comparable without guessing units.
    """
    text = str(value).strip().casefold()
    if text in ("", "-", "—", "n/a"):
        return None
    if _NUMBER.fullmatch(text):
        return (0, Decimal(text.replace(",", "")))
    if re.fullmatch(r"0x[0-9a-f]+", text):
        return (0, Decimal(int(text, 16)))
    return (1, tuple((0, int(part)) if part.isdecimal() else (1, part)
                     for part in _PARTS.split(text)))


class SortableTreeview(ttk.Treeview):
    """Headings toggle ascending/descending; rows retain IDs and parent/selection.

    Refilled tables reapply their current sort once at idle, rather than sorting
    after each insertion. The main browser can remember one sort per tab.
    """
    def __init__(self, *args, **kwargs):
        self._sort_column = None
        self._sort_descending = False
        self._sort_labels = {}
        self._sort_context = None
        self._sort_contexts = {}
        self._sort_pending = None
        super().__init__(*args, **kwargs)

    def heading(self, column, option=None, **kwargs):
        if kwargs:
            if "text" in kwargs:
                self._sort_labels[column] = kwargs["text"]
                kwargs["text"] = self._heading_text(column)
            kwargs.setdefault("command", lambda c=column: self.sort_by(c))
        return super().heading(column, option, **kwargs)

    def _heading_text(self, column):
        text = self._sort_labels.get(column, "")
        return text + (" ▼" if self._sort_descending else " ▲") if column == self._sort_column else text

    def _headings(self):
        for column in self._sort_labels:
            super().heading(column, text=self._heading_text(column))

    def set_sort_context(self, context):
        if context == self._sort_context:
            return
        self._sort_contexts[self._sort_context] = (self._sort_column, self._sort_descending)
        self._sort_context = context
        self._sort_column, self._sort_descending = self._sort_contexts.get(context, (None, False))
        self._headings()
        self._request_sort()

    def sort_by(self, column):
        self._sort_descending = not self._sort_descending if column == self._sort_column else False
        self._sort_column = column
        self._headings()
        self._cancel_sort()
        self._apply_sort()

    def _apply_sort(self):
        self._sort_pending = None
        if self._sort_column is None:
            return
        def siblings(parent):
            present, missing = [], []
            for iid in self.get_children(parent):
                value = self.item(iid, "text") if self._sort_column == "#0" else self.set(iid, self._sort_column)
                key = value_key(value)
                (missing if key is None else present).append((key, iid))
            present.sort(key=lambda row: row[0], reverse=self._sort_descending)
            for index, (_, iid) in enumerate(present + missing):
                self.move(iid, parent, index)
                siblings(iid)
        siblings("")

    def _request_sort(self):
        if self._sort_column is not None and self._sort_pending is None:
            self._sort_pending = self.after_idle(self._apply_sort)

    def _cancel_sort(self):
        if self._sort_pending is not None:
            self.after_cancel(self._sort_pending)
            self._sort_pending = None

    def insert(self, *args, **kwargs):
        result = super().insert(*args, **kwargs)
        self._request_sort()
        return result

    def item(self, item, option=None, **kwargs):
        result = super().item(item, option, **kwargs)
        if kwargs:
            self._request_sort()
        return result

    def set(self, item, column=None, value=None):
        result = super().set(item, column, value)
        if value is not None:
            self._request_sort()
        return result

    def destroy(self):
        self._cancel_sort()
        super().destroy()
