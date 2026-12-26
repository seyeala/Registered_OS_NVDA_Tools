"""What can go wrong."""


class RouteError(Exception):
    """A route that cannot be added, or a path that cannot be written."""


class NotFound(Exception):
    """No route fits the path."""


class NotAllowed(Exception):
    """Routes fit the path, but none accepts the method."""

    def __init__(self, allowed):
        super().__init__("allowed: " + ", ".join(allowed))
        self.allowed = allowed
