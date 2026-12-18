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
from pydantic_ai.settings import ModelSettings

from agent_runtime.config import resolve_secret
from agent_runtime.contracts import ConfigError, ModelEntry, ProviderProfile, RuntimeConfig

__all__ = ["Builder", "adapters", "build", "model_name", "register", "request_settings"]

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


# What an openai-compatible profile with no credential_ref sends as its key. The OpenAI client
# needs one; given none, it would read $OPENAI_API_KEY and send that key to the profile's URL.
NO_API_KEY = "api-key-not-set"

# Values the OpenAI client reads from $OPENAI_ORG_ID, $OPENAI_PROJECT_ID, $OPENAI_ADMIN_KEY and
# $OPENAI_WEBHOOK_SECRET when it is not given them. The first two go out as headers on every
# request, so a profile would send the operator's OpenAI account ids to its own host.
_AMBIENT_OPENAI_SETTINGS = ("organization", "project", "admin_api_key", "webhook_secret")


def request_settings(provider: ProviderProfile) -> ModelSettings:
    """The profile's per-request limits: ``timeout`` applies to each attempt, and the client
    retries a failed request at most ``max_retries`` times (ADR-0011)."""
    return ModelSettings(timeout=provider.timeout_s, max_retries=provider.max_retries)


def _own_settings_only(provider: OpenAIProvider | DeepSeekProvider) -> None:
    """Drop what the provider's OpenAI client took from the environment beyond its profile."""
    for name in _AMBIENT_OPENAI_SETTINGS:
        setattr(provider.client, name, None)


@register("openai-compatible")
def _openai_compatible(provider: ProviderProfile, entry: ModelEntry) -> Model:
    """The base URL comes only from ``base_url_env`` and the key only from ``credential_ref``:
    never from $OPENAI_BASE_URL or $OPENAI_API_KEY, which the OpenAI client reads otherwise,
    and no other $OPENAI_* setting reaches the profile's host."""
    if provider.base_url_env is None:
        raise ConfigError(f"openai-compatible provider {provider.id!r} needs base_url_env")
    openai_provider = OpenAIProvider(
        base_url=_env(provider.base_url_env, "base URL"),
        api_key=_secret(provider) or NO_API_KEY,
    )
    _own_settings_only(openai_provider)
    return OpenAIChatModel(
        model_name(entry), provider=openai_provider, settings=request_settings(provider)
    )


@register("deepseek")
def _deepseek(provider: ProviderProfile, entry: ModelEntry) -> Model:
    deepseek_provider = DeepSeekProvider(api_key=_secret(provider))
    _own_settings_only(deepseek_provider)
    return OpenAIChatModel(
        model_name(entry), provider=deepseek_provider, settings=request_settings(provider)
    )


@register("test")
def _test(provider: ProviderProfile, entry: ModelEntry) -> Model:
    return TestModel()
