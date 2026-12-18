"""WP25: sampling settings, the task's run record and the OpenTelemetry export, offline."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import agents, config, models, patterns
from agent_runtime.agents import telemetry
from agent_runtime.contracts import (
    AgentDef,
    ModeDef,
    ModelEntry,
    ProviderProfile,
    ResolvedRun,
    RunRecord,
    RuntimeConfig,
)
from tests.conftest import FakeEngine

SEEN: list[dict[str, Any]] = []


def answer(messages: Any, info: AgentInfo) -> ModelResponse:
    SEEN.append(dict(info.model_settings or {}))
    # FunctionModel reports its own model_name; tests/integration/test_run_record.py checks a
    # reported name that differs from the configured one, on the OpenAI model class.
    return ModelResponse(parts=[TextPart("the answer")])


class NoSeedModel(FunctionModel):
    """A model class that, like some providers' classes, does not send ``seed``."""

    unsupported_settings = frozenset({"seed"})


@models.register("wp25-function")
def _function(provider: ProviderProfile, entry: ModelEntry) -> FunctionModel:
    model_class = NoSeedModel if entry.id == "no-seed" else FunctionModel
    return model_class(answer, model_name=entry.id)


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    SEEN.clear()
    yield
    SEEN.clear()


def _config(**sampling: Any) -> RuntimeConfig:
    provider = ProviderProfile(
        id="fn",
        adapter="wp25-function",
        access_class="local",
        models=[
            ModelEntry(id="plain", capabilities=["chat"]),
            ModelEntry(id="no-seed", capabilities=["noseed"]),
        ],
        **sampling,
    )
    return RuntimeConfig(
        providers={"fn": provider},
        agents={
            "a.chat": AgentDef(id="a.chat", instructions="x", model_profile="fn/chat"),
            "a.noseed": AgentDef(id="a.noseed", instructions="x", model_profile="fn/noseed"),
        },
        tools={},
        modes={},
    )


# -- sampling settings ---------------------------------------------------------------------


def test_profile_sampling_settings_reach_the_model() -> None:
    cfg = _config(temperature=0.0, seed=7)
    agent = agents.build(cfg.agents["a.chat"], cfg, FakeEngine())
    assert agent.model_settings == {"temperature": 0.0, "seed": 7}
    assert asyncio.run(agent.run("hi")).output == "the answer"
    assert SEEN[0]["temperature"] == 0.0 and SEEN[0]["seed"] == 7


def test_unset_sampling_settings_are_not_sent() -> None:
    cfg = _config()
    agent = agents.build(cfg.agents["a.chat"], cfg, FakeEngine())
    assert agent.model_settings is None
    asyncio.run(agent.run("hi"))
    assert "temperature" not in SEEN[0] and "seed" not in SEEN[0]


def test_a_setting_the_model_does_not_send_is_left_out_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cfg = _config(temperature=0.5, seed=7)
    model = models.build("fn/noseed", cfg)
    with caplog.at_level(logging.WARNING, logger="agent_runtime.models"):
        settings = models.sampling_settings("fn/noseed", cfg, model)
    assert settings == {"temperature": 0.5}
    assert "provider 'fn' sets seed, which model function:no-seed" in caplog.text


def test_the_openai_classes_send_both(sample_config: RuntimeConfig, monkeypatch: Any) -> None:
    monkeypatch.setenv("NVIDIA_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("NVIDIA_CHAT_MODEL", "fake/nvidia-model")
    monkeypatch.setenv("NVIDIA_API_KEY", "fake-key")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-key")
    monkeypatch.setenv("DEEPSEEK_CHAT_MODEL", "fake-deepseek-model")
    for provider_id in ("nvidia-catalog", "deepseek"):
        ref = f"{provider_id}/chat"
        sample_config.providers[provider_id].temperature = 0.0
        sample_config.providers[provider_id].seed = 3
        model = models.build(ref, sample_config)
        expected = {"temperature": 0.0, "seed": 3}
        assert models.sampling_settings(ref, sample_config, model) == expected


def _openai(name: str, **profile: Any) -> Any:
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.profiles.openai import OpenAIModelProfile, openai_model_profile
    from pydantic_ai.providers.openai import OpenAIProvider

    base = openai_model_profile(name)
    merged = OpenAIModelProfile(**{**dict(base or {}), **profile})
    provider = OpenAIProvider(base_url="http://127.0.0.1:9/v1", api_key="fake-key")
    return OpenAIChatModel(name, provider=provider, profile=merged)


@pytest.mark.parametrize(
    ("profile", "sent"),
    [
        ({}, {"temperature": 0.0, "seed": 3}),
        # a provider that rejects temperature, named in the model's profile
        ({"openai_unsupported_model_settings": ("temperature",)}, {"seed": 3}),
        # a model that always reasons: the OpenAI classes drop sampling settings
        (
            {"openai_supports_reasoning": True, "openai_supports_reasoning_effort_none": False},
            {"seed": 3},
        ),
        # a model that reasons by default
        (
            {
                "openai_supports_reasoning": True,
                "openai_supports_reasoning_effort_none": True,
                "thinking_enabled_by_default": True,
            },
            {"seed": 3},
        ),
        # a model that can reason but does not by default
        (
            {
                "openai_supports_reasoning": True,
                "openai_supports_reasoning_effort_none": True,
                "thinking_enabled_by_default": False,
            },
            {"temperature": 0.0, "seed": 3},
        ),
    ],
)
def test_settings_the_openai_profile_drops_are_left_out(
    profile: dict[str, Any], sent: dict[str, Any]
) -> None:
    cfg = _config(temperature=0.0, seed=3)
    model = _openai("chat-model", **profile)
    assert models.sampling_settings("fn/chat", cfg, model) == sent


def test_config_loads_sampling_settings(tmp_path: Any) -> None:
    (tmp_path / "providers.yaml").write_text(
        "providers:\n"
        "  - {id: t, adapter: test, access_class: local, temperature: 0.2, seed: 11,\n"
        "     models: [{id: m, capabilities: [chat]}]}\n"
    )
    for name in ("agents", "tools"):
        (tmp_path / f"{name}.yaml").write_text(f"{name}: []\n")
    provider = config.load(tmp_path).providers["t"]
    assert (provider.temperature, provider.seed) == (0.2, 11)


# -- run record ----------------------------------------------------------------------------


def _resolved(cfg: RuntimeConfig, agent: str = "a.chat") -> ResolvedRun:
    mode = ModeDef(id="standard", version=3, pattern="single")
    return ResolvedRun(agent=cfg.agents[agent], mode=mode, params={}, input="Answer it.")


def test_the_record_names_mode_model_reported_name_and_settings() -> None:
    cfg = _config(temperature=0.0, seed=7)
    built = agents.build_all(cfg, FakeEngine())
    run = _resolved(cfg)
    used: patterns.AgentsUsed = {}
    output, _ = asyncio.run(patterns.execute(run, built.__getitem__, agents_used=used))
    assert output == "the answer"
    record = RunRecord.model_validate(patterns.run_record(run, used))
    assert record.model_dump() == {
        "mode": "standard@3",
        "pattern": "single",
        "agents": [
            {
                "agent": "a.chat",
                "model": "function:plain",
                "reported": ["plain"],
                "settings": {"temperature": 0.0, "seed": 7},
            }
        ],
    }


def test_the_record_is_filled_when_the_pattern_fails() -> None:
    def broken(messages: Any, info: AgentInfo) -> ModelResponse:
        raise RuntimeError("provider down")

    agent = Agent(FunctionModel(broken, model_name="m"), name="a.chat")
    cfg = _config()
    run = _resolved(cfg)
    used: patterns.AgentsUsed = {}
    with pytest.raises(RuntimeError):
        asyncio.run(patterns.execute(run, {"a.chat": agent}.__getitem__, agents_used=used))
    (entry,) = patterns.run_record(run, used)["agents"]
    assert (entry["agent"], entry["reported"]) == ("a.chat", [])
    assert entry["model"] == "function:m"


def test_a_failed_run_still_names_the_models_that_answered() -> None:
    def no_valid_output(messages: Any, info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart("not a number")], model_name="vendor/m-1")

    agent = Agent(
        FunctionModel(no_valid_output, model_name="m"), name="a.chat", output_type=int, retries=0
    )
    cfg = _config()
    run = _resolved(cfg)
    used: patterns.AgentsUsed = {}
    with pytest.raises(Exception):  # noqa: B017 - the pattern's own error for spent retries
        asyncio.run(patterns.execute(run, {"a.chat": agent}.__getitem__, agents_used=used))
    (entry,) = patterns.run_record(run, used)["agents"]
    assert entry["reported"] == ["m"]


def test_without_agents_used_nothing_is_recorded() -> None:
    cfg = _config()
    built = agents.build_all(cfg, FakeEngine())
    output, _ = asyncio.run(patterns.execute(_resolved(cfg), built.__getitem__))
    assert output == "the answer"


# -- OpenTelemetry -------------------------------------------------------------------------


def test_export_is_off_unless_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    for value in (None, "", "0"):
        if value is None:
            monkeypatch.delenv(telemetry.ENV, raising=False)
        else:
            monkeypatch.setenv(telemetry.ENV, value)
        telemetry.instrumentation.cache_clear()
        assert telemetry.instrumentation() is None
    telemetry.instrumentation.cache_clear()


def test_export_on_builds_an_otlp_exporter_without_sending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(telemetry.ENV, "1")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9")
    telemetry.instrumentation.cache_clear()
    try:
        settings = telemetry.instrumentation()
        assert settings is not None and settings.include_content is False
        cfg = _config()
        assert agents.build(cfg.agents["a.chat"], cfg, FakeEngine()).instrument is settings
    finally:
        telemetry.instrumentation.cache_clear()


@pytest.mark.parametrize("content", [False, True])
def test_spans_name_the_models_and_hold_content_only_when_asked(content: bool) -> None:
    exporter = InMemorySpanExporter()
    settings = telemetry.settings_for(exporter, content=content, batch=False)
    agent = Agent(FunctionModel(answer, model_name="plain"), name="a.chat")
    agent.instrument = settings
    asyncio.run(agent.run("the secret question"))
    spans = exporter.get_finished_spans()
    assert {span.resource.attributes["service.name"] for span in spans} == {"agent-runtime"}
    attributes = [dict(span.attributes or {}) for span in spans]
    assert any(a.get("gen_ai.response.model") == "plain" for a in attributes)
    assert ("the secret question" in str(attributes)) is content
