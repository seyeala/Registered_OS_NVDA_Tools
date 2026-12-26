"""The document: a text, its styles and its history."""

from contextlib import contextmanager

from . import styles
from .history import History


class Document:
    def __init__(self, text=""):
        self.text = text
        self._styles = {}
        self._history = History()
        self._typed_to = None  # where the last typed character ended
        self._in_group = False

    def insert(self, pos, text):
        self._check(pos, pos)
        going_on = len(text) == 1 and pos == self._typed_to
        if not going_on:
            self._begin()
        self.text = self.text[:pos] + text + self.text[pos:]
        styles.make_room(self._styles, pos, len(text))
        self._typed_to = pos + 1 if len(text) == 1 and text != "\n" else None

    def delete(self, start, end):
        self._check(start, end)
        self._begin()
        self.text = self.text[:start] + self.text[end:]
        styles.close_up(self._styles, start, end)

    def style(self, start, end, name):
        self._check(start, end)
        self._begin()
        styles.add(self._styles, start, end, name)

    def unstyle(self, start, end, name):
        self._check(start, end)
        self._begin()
        styles.remove(self._styles, start, end, name)

    def spans(self):
        return styles.listed(self._styles)

    def undo(self):
        return self._go(self._history.back)

    def redo(self):
        return self._go(self._history.forward)

    @contextmanager
    def group(self):
        self._begin()
        self._in_group = True
        try:
            yield self
        finally:
            self._in_group = False

    def _begin(self):
        """Remember the state before a step."""
        if not self._in_group:
            self._history.record(self._state())

    def _state(self):
        return self.text, dict(self._styles)

    def _go(self, move):
        if self._in_group:
            raise RuntimeError("not inside a group")
        state = move(self._state())
        if state is None:
            return False
        self.text, self._styles = state
        return True

    def _check(self, start, end):
        if not 0 <= start <= end <= len(self.text):
            raise ValueError(f"no range {start}, {end} in {len(self.text)} characters")
