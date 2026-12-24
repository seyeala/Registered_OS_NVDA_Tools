"""Model registry: adapter name -> builder that returns a pydantic_ai Model.

This is the only module that imports provider classes.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable

from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.profiles.openai import SAMPLING_PARAMS as OPENAI_SAMPLING_PARAMS
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from agent_runtime.config import resolve_secret
from agent_runtime.contracts import ConfigError, ModelEntry, ProviderProfile, RuntimeConfig

__all__ = [
    "SAMPLING_SETTINGS",
    "Builder",
    "adapters",
    "build",
    "model_name",
    "register",
    "request_settings",
    "sampling_settings",
]

logger = logging.getLogger(__name__)

# The profile's sampling settings (WP25), sent with every request where the model supports them.
SAMPLING_SETTINGS = ("temperature", "seed")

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


def _provider(profile_ref: str, config: RuntimeConfig) -> ProviderProfile:
    provider = config.providers.get(profile_ref.partition("/")[0])
    if provider is None:
        raise ConfigError(f"unknown provider in model profile {profile_ref!r}")
    return provider


def _ignored(model: Model) -> frozenset[str]:
    """The settings ``model`` does not send: those its class declares; for the OpenAI classes,
    those its model profile adds; and the sampling settings of a model that reasons by default,
    which the OpenAI classes drop from every request (agents set no reasoning effort)."""
    profile = model.profile
    ignored = frozenset(type(model).unsupported_settings) | frozenset(
        profile.get("openai_unsupported_model_settings", ())
    )
    if profile.get("openai_supports_reasoning", False):
        efforts = profile.get("openai_reasoning_efforts")
        can_stop = (
            "none" in efforts
            if efforts is not None
            else profile.get("openai_supports_reasoning_effort_none", False)
        )
        if not can_stop or profile.get("thinking_enabled_by_default", False):
            ignored |= frozenset(OPENAI_SAMPLING_PARAMS)
    return ignored


def sampling_settings(profile_ref: str, config: RuntimeConfig, model: Model) -> ModelSettings:
    """The profile's ``temperature`` and ``seed`` that ``model`` sends (WP25).

    A setting the model class does not send (Pydantic AI's ``Model.unsupported_settings``) is
    left out, with a warning, so a task's record names only what its requests carried. Sent
    is not honoured: a service behind an OpenAI-compatible API may still ignore a field.
    """
    provider = _provider(profile_ref, config)
    ignored = _ignored(model)
    settings: dict[str, object] = {}
    for name in SAMPLING_SETTINGS:
        value = getattr(provider, name)
        if value is None:
            continue
        if name in ignored:
            logger.warning(
                "provider %r sets %s, which model %s does not send; leaving it out",
                provider.id,
                name,
                model.model_id,
            )
            continue
        settings[name] = value
    return ModelSettings(**settings)  # type: ignore[typeddict-item]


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


STREAM_TRIES = 3  # for an answer whose stream breaks off


class _StreamedChatModel(OpenAIChatModel):
    """Asks for each response as a stream and returns it whole."""

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        for left in range(STREAM_TRIES - 1, -1, -1):
            try:
                async with self.request_stream(
                    messages, model_settings, model_request_parameters
                ) as stream:
                    async for _ in stream:
                        pass
                    return stream.get()
            except ModelHTTPError:  # the client has already repeated what can be repeated
                raise
            except ModelAPIError:  # the connection broke on the way
                if not left:
                    raise
        raise AssertionError  # not reached


def _chat_model(
    profile: ProviderProfile, entry: ModelEntry, provider: OpenAIProvider | DeepSeekProvider
) -> Model:
    settings = request_settings(profile)
    if not profile.stream:
        return OpenAIChatModel(model_name(entry), provider=provider, settings=settings)
    # Without a finish reason a stream was cut off: an error, not a short answer.
    whole = OpenAIModelProfile(openai_chat_streaming_requires_finish_reason=True)
    return _StreamedChatModel(
        model_name(entry), provider=provider, settings=settings, profile=whole
    )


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
    return _chat_model(provider, entry, openai_provider)


@register("deepseek")
def _deepseek(provider: ProviderProfile, entry: ModelEntry) -> Model:
    deepseek_provider = DeepSeekProvider(api_key=_secret(provider))
    _own_settings_only(deepseek_provider)
    return _chat_model(provider, entry, deepseek_provider)


@register("test")
def _test(provider: ProviderProfile, entry: ModelEntry) -> Model:
    return TestModel()
