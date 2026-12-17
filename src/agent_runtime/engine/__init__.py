"""Engine registry. ``ENGINE`` (default ``dbos``) selects the implementation.

``temporal`` is imported only when selected, so a DBOS deployment never loads ``temporalio``.
"""

from __future__ import annotations

import os
import signal
import threading
from collections.abc import Callable

from agent_runtime.contracts import ConfigError, RuntimeConfig, TaskEngine
from agent_runtime.engine.dbos_engine import DBOSEngine

__all__ = ["EngineFactory", "create", "names", "register", "serve"]

EngineFactory = Callable[[RuntimeConfig, str], TaskEngine]


def _temporal(config: RuntimeConfig, database_url: str) -> TaskEngine:
    from agent_runtime.engine.temporal_engine import TemporalEngine

    return TemporalEngine(config, database_url)


_ENGINES: dict[str, EngineFactory] = {"dbos": DBOSEngine, "temporal": _temporal}


def register(name: str) -> Callable[[EngineFactory], EngineFactory]:
    def deco(fn: EngineFactory) -> EngineFactory:
        _ENGINES[name] = fn
        return fn

    return deco


def names() -> list[str]:
    return sorted(_ENGINES)


def create(config: RuntimeConfig, database_url: str, name: str | None = None) -> TaskEngine:
    """Create the engine named ``name``, else ``$ENGINE``, else ``dbos``."""
    key = name or os.environ.get("ENGINE") or "dbos"
    factory = _ENGINES.get(key)
    if factory is None:
        raise ConfigError(f"unknown engine {key!r}; valid engines: {names()}")
    return factory(config, database_url)


CHECK_SECONDS = 1.0


def serve(eng: TaskEngine, ready: Callable[[], None] | None = None) -> None:
    """Start ``eng`` as a worker and block until SIGTERM or SIGINT.

    An engine whose worker can stop on its own (Temporal's) has ``check()``, which raises once
    it has: ``serve()`` then shuts the engine down and raises that error, so the process ends.
    """
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    eng.start()
    if ready is not None:
        ready()
    check: Callable[[], None] | None = getattr(eng, "check", None)
    try:
        while not stop.wait(None if check is None else CHECK_SECONDS):
            if check is not None:
                check()
    finally:
        shutdown = getattr(eng, "shutdown", None)
        if shutdown is not None:
            shutdown()
