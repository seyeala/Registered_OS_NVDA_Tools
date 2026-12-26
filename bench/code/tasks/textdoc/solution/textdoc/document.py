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
        if not text:
            return
        with self._step(going_on=len(text) == 1 and pos == self._typed_to):
            self._insert(pos, text)
        self._typed_to = pos + 1 if len(text) == 1 and text != "\n" else None

    def delete(self, start, end):
        self._check(start, end)
        with self._step():
            self._delete(start, end)

    def replace(self, old, new):
        if not old:
            raise ValueError("nothing to look for")
        found = []
        at = self.text.find(old)
        while at >= 0:
            found.append(at)
            at = self.text.find(old, at + len(old))
        with self._step():
            for at in reversed(found):
                # Behind its first character, the new text gets the styles of that one.
                self._insert(at + 1, new)
                self._delete(at + 1 + len(new), at + len(new) + len(old))
                self._delete(at, at + 1)
        return len(found)

    def style(self, start, end, name):
        self._check(start, end)
        with self._step():
            styles.add(self._styles, start, end, name)

    def unstyle(self, start, end, name):
        self._check(start, end)
        with self._step():
            styles.remove(self._styles, start, end, name)

    def spans(self):
        return styles.listed(self._styles)

    def undo(self):
        return self._go(self._history.back)

    def redo(self):
        return self._go(self._history.forward)

    @contextmanager
    def group(self):
        before = self._state()
        outer = self._in_group
        self._typed_to = None
        self._in_group = True
        try:
            yield self
        except BaseException:
            self._restore(before)
            raise
        finally:
            self._in_group = outer
            self._typed_to = None
        if not outer and self._state() != before:
            self._history.record(before)

    @contextmanager
    def _step(self, going_on=False):
        """Around one edit: record it, unless it changes nothing or belongs to the last step."""
        before = self._state()
        yield
        if self._state() != before:
            self._typed_to = None
            if not self._in_group and not going_on:
                self._history.record(before)

    def _insert(self, pos, text):
        self.text = self.text[:pos] + text + self.text[pos:]
        styles.make_room(self._styles, pos, len(text))

    def _delete(self, start, end):
        self.text = self.text[:start] + self.text[end:]
        styles.close_up(self._styles, start, end)

    def _state(self):
        return self.text, self.spans()

    def _restore(self, state):
        self.text, spans = state
        self._styles = {}
        for start, end, name in spans:
            styles.add(self._styles, start, end, name)

    def _go(self, move):
        if self._in_group:
            raise RuntimeError("not inside a group")
        state = move(self._state())
        if state is None:
            return False
        self._typed_to = None
        self._restore(state)
        return True

    def _check(self, start, end):
        if not 0 <= start <= end <= len(self.text):
            raise ValueError(f"no range {start}, {end} in {len(self.text)} characters")
