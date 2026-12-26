"""The router: a list of routes."""

from dataclasses import dataclass, field
from typing import Any

from .errors import NotAllowed, NotFound, RouteError
from .pattern import Pattern
from .segments import LITERAL


@dataclass(frozen=True)
class Found:
    handler: Any
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Route:
    pattern: Pattern
    handler: Any
    methods: frozenset
    name: str | None


class Router:
    def __init__(self):
        self._routes = []
        self._named = {}

    def add(self, pattern, handler, methods=("GET",), name=None):
        methods = frozenset(methods)
        if "GET" in methods:
            methods |= {"HEAD"}
        route = Route(Pattern(pattern), handler, methods, name)
        for other in self._routes:
            if other.pattern.source == pattern and other.methods & methods:
                raise RouteError(f"{pattern} is there already")
        self._routes.append(route)
        if name is not None:
            if name in self._named:
                raise RouteError(f"the name {name} is taken")
            self._named[name] = route

    def find(self, method, path):
        fitting = []
        for route in self._routes:
            params = route.pattern.fit(path)
            if params is not None:
                fitting.append((route, params))
        if not fitting:
            raise NotFound(path)
        # The more literal a pattern is, the better.
        route, params = max(
            fitting, key=lambda one: sum(s.kind == LITERAL for s in one[0].pattern.segments)
        )
        if method not in route.methods:
            raise NotAllowed(sorted(route.methods))
        return Found(route.handler, params)

    def path(self, name, params=None):
        if name not in self._named:
            raise RouteError(f"no route {name!r}")
        return self._named[name].pattern.fill(params or {})
