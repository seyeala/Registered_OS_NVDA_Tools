"""Model registry: adapter name -> builder that returns a pydantic_ai Model.

This is the only module that imports provider classes.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.providers.openai import OpenAIProvider

from agent_runtime.config import resolve_secret
from agent_runtime.contracts import ConfigError, ModelEntry, ProviderProfile, RuntimeConfig

__all__ = ["Builder", "adapters", "build", "model_name", "register"]

# A builder receives the provider profile and the chosen model entry.
Builder = Callable[[ProviderProfile, ModelEntry], Model]

_ADAPTERS: dict[str, Builder] = {}


def register(adapter: str) -> Callable[[Builder], Builder]:
    """Register a builder under ``adapter``, the value used in providers.yaml."""

    def deco(fn: Builder) -> Builder:
        _ADAPTERS[adapter] = fn
        return fn

    return deco


def adapters() -> list[str]:
    return sorted(_ADAPTERS)


def build(profile_ref: str, config: RuntimeConfig) -> Model:
    """Build the model for ``"provider_id/capability"``.

    Uses the first model of that provider that lists the capability.
    """
    provider_id, _, capability = profile_ref.partition("/")
    provider = config.providers.get(provider_id)
    if provider is None:
        raise ConfigError(f"unknown provider {provider_id!r} in model profile {profile_ref!r}")
    entry = next((m for m in provider.models if capability in m.capabilities), None)
    if entry is None:
        raise ConfigError(f"provider {provider_id!r} has no model with capability {capability!r}")
    builder = _ADAPTERS.get(provider.adapter)
    if builder is None:
        raise ConfigError(
            f"unknown model adapter {provider.adapter!r} for provider {provider_id!r}; "
            f"valid adapters: {adapters()}"
        )
    return builder(provider, entry)


def model_name(entry: ModelEntry) -> str:
    """The model id, read from ``id`` or from the env var named by ``id_env``."""
    if entry.id:
        return entry.id
    if entry.id_env:
        value = os.environ.get(entry.id_env)
        if not value:
            raise ConfigError(f"environment variable {entry.id_env!r} (model id) is not set")
        return value
    raise ConfigError("model entry needs 'id' or 'id_env'")


def _env(name: str | None, what: str) -> str | None:
    if name is None:
        return None
    value = os.environ.get(name)
    if not value:
        raise ConfigError(f"environment variable {name!r} ({what}) is not set")
    return value


def _secret(provider: ProviderProfile) -> str | None:
    return resolve_secret(provider.credential_ref) if provider.credential_ref else None


@register("openai-compatible")
def _openai_compatible(provider: ProviderProfile, entry: ModelEntry) -> Model:
    return OpenAIChatModel(
        model_name(entry),
        provider=OpenAIProvider(
            base_url=_env(provider.base_url_env, "base URL"), api_key=_secret(provider)
        ),
    )


@register("deepseek")
def _deepseek(provider: ProviderProfile, entry: ModelEntry) -> Model:
    return OpenAIChatModel(model_name(entry), provider=DeepSeekProvider(api_key=_secret(provider)))


@register("test")
def _test(provider: ProviderProfile, entry: ModelEntry) -> Model:
    return TestModel()
