"""Workspace adapter registry: adapter name -> factory that returns a ``WorkspaceAdapter``.

The architecture plan reaches workspace adapters through the tool registry, so the registry
lives here. No adapter ships with this package: real adapters (Windows Workspace, CH
Workspace) are private. A profile's ``adapter`` is either a name registered here or an import
path ``"pkg.module:factory"``, so a private adapter plugs in without editing this package.
See docs/WORKSPACE_ADAPTERS.md and ADR-0007.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable

from agent_runtime.contracts import ConfigError, WorkspaceAdapter, WorkspaceProfile

__all__ = ["AdapterFactory", "create", "names", "register"]

# Receives the profile; resolves its credential_ref when it needs the secret, not before.
AdapterFactory = Callable[[WorkspaceProfile], WorkspaceAdapter]

_ADAPTERS: dict[str, AdapterFactory] = {}


def register(name: str) -> Callable[[AdapterFactory], AdapterFactory]:
    """Register a factory under ``name``, the value a profile's ``adapter`` gives."""

    def deco(fn: AdapterFactory) -> AdapterFactory:
        _ADAPTERS[name] = fn
        return fn

    return deco


def names() -> list[str]:
    return sorted(_ADAPTERS)


def create(profile: WorkspaceProfile) -> WorkspaceAdapter:
    """Build the adapter ``profile`` names. Contacts nothing: the factory only constructs.

    Raises ``ConfigError`` for an unknown name, an import path that does not lead to a
    callable, a factory that fails with ``TypeError`` or ``ValueError``, or a result that does
    not implement ``WorkspaceAdapter``.
    """
    factory = _ADAPTERS.get(profile.adapter) or _import_factory(profile)
    try:
        adapter = factory(profile)
    except (TypeError, ValueError) as exc:  # a factory with the wrong signature or bad options
        raise ConfigError(
            f"workspace {profile.id!r}: adapter {profile.adapter!r} could not be built: {exc}"
        ) from exc
    if not isinstance(adapter, WorkspaceAdapter):
        raise ConfigError(
            f"workspace {profile.id!r}: adapter {profile.adapter!r} returned "
            f"{type(adapter).__name__}, which does not implement WorkspaceAdapter"
        )
    return adapter


def _import_factory(profile: WorkspaceProfile) -> AdapterFactory:
    module_name, sep, attr = profile.adapter.partition(":")
    if not sep:
        raise ConfigError(
            f"workspace {profile.id!r}: unknown adapter {profile.adapter!r}; registered "
            f"adapters: {names()}, or give an import path 'pkg.module:factory'"
        )
    try:
        factory = getattr(importlib.import_module(module_name), attr)
    except (ImportError, AttributeError, ValueError) as exc:  # ValueError: empty module name
        raise ConfigError(
            f"workspace {profile.id!r}: cannot import adapter {profile.adapter!r}: {exc}"
        ) from exc
    if not callable(factory):
        raise ConfigError(
            f"workspace {profile.id!r}: adapter {profile.adapter!r} is a "
            f"{type(factory).__name__}, not a factory"
        )
    return factory
