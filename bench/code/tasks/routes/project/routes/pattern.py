"""Patterns: reading them, fitting them to a path and filling them in."""

from urllib.parse import quote, unquote

from .errors import RouteError
from .segments import INT, LITERAL, REST, read_int, read_segment


def split(path):
    return [] if path == "/" else path[1:].split("/")


class Pattern:
    def __init__(self, source):
        if not source.startswith("/"):
            raise RouteError(f"{source!r} does not start with /")
        self.source = source
        self.segments = [read_segment(part) for part in split(source)]
        self.names = [s.text for s in self.segments if s.kind != LITERAL]
        if len(set(self.names)) < len(self.names):
            raise RouteError(f"a parameter is there twice in {source}")
        if any(s.kind == REST for s in self.segments[:-1]):
            raise RouteError(f"a rest parameter is not last in {source}")

    def fit(self, path):
        """The parameters of a path, or None if it does not fit."""
        if not path.startswith("/"):
            return None
        parts = split(unquote(path))
        params = {}
        for at, segment in enumerate(self.segments):
            if at >= len(parts) or not parts[at]:
                return None
            if segment.kind == REST:
                params[segment.text] = "/".join(parts[at:])
                return params
            if segment.kind == LITERAL:
                if parts[at] != segment.text:
                    return None
            elif segment.kind == INT:
                value = read_int(parts[at])
                if value is None:
                    return None
                params[segment.text] = value
            else:
                params[segment.text] = parts[at]
        return params if len(parts) == len(self.segments) else None

    def fill(self, params):
        """The path for these parameters."""
        if set(params) != set(self.names):
            raise RouteError(f"{self.source} takes {self.names}, not {sorted(params)}")
        parts = []
        for segment in self.segments:
            if segment.kind == LITERAL:
                parts.append(segment.text)
                continue
            value = params[segment.text]
            if segment.kind == INT:
                if not isinstance(value, int) or value < 0:
                    raise RouteError(f"{segment.text} is no number from 0 up")
            elif not isinstance(value, str) or not value:
                raise RouteError(f"{segment.text} is no text")
            parts.append(quote(str(value)))
        return "/" + "/".join(parts)
