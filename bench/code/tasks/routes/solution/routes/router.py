"""The router: a list of routes."""

from dataclasses import dataclass, field
from typing import Any

from .errors import NotAllowed, NotFound, RouteError
from .pattern import Pattern
from .segments import REST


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
            if other.pattern.shape == route.pattern.shape and other.methods & methods:
                raise RouteError(f"{pattern} is there already")
        if name in self._named:
            raise RouteError(f"the name {name} is taken")
        self._routes.append(route)
        if name is not None:
            self._named[name] = route

    def mount(self, prefix, router, name=""):
        if any(s.kind == REST for s in Pattern(prefix).segments):
            raise RouteError(f"a rest parameter in the prefix {prefix}")
        # Tried out on a copy, so that all of the routes are added or none.
        trial = Router()
        trial._routes = list(self._routes)
        trial._named = dict(self._named)
        for route in list(router._routes):
            source = route.pattern.source
            if prefix != "/":
                source = prefix if source == "/" else prefix + source
            full = f"{name}.{route.name}" if name and route.name is not None else route.name
            trial.add(source, route.handler, route.methods, full)
        self._routes, self._named = trial._routes, trial._named

    def find(self, method, path):
        fitting = []
        for route in self._routes:
            params = route.pattern.fit(path)
            if params is not None:
                fitting.append((route, params))
        if not fitting:
            raise NotFound(path)
        allowed = [one for one in fitting if method in one[0].methods]
        if not allowed:
            raise NotAllowed(sorted(set().union(*(route.methods for route, _ in fitting))))
        route, params = min(allowed, key=lambda one: one[0].pattern.rank)
        return Found(route.handler, params)

    def path(self, name, params=None):
        if name not in self._named:
            raise RouteError(f"no route {name!r}")
        return self._named[name].pattern.fill(params or {})
