"""What can be undone and redone."""


class History:
    """States of the document before each step, and those that were undone."""

    def __init__(self):
        self._past = []
        self._future = []

    def record(self, state):
        self._past.append(state)
        self._future.clear()

    def back(self, now):
        """The state before the last step, or None."""
        if not self._past:
            return None
        self._future.append(now)
        return self._past.pop()

    def forward(self, now):
        if not self._future:
            return None
        self._past.append(now)
        return self._future.pop()
