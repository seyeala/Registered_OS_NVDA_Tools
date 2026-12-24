"""WP3: model registry builds every adapter offline."""

from __future__ import annotations

import json
from typing import Any

import httpx2
import pytest
from pydantic_ai import Agent, ModelAPIError
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.test import TestModel

from agent_runtime import models
from agent_runtime.contracts import ConfigError, ProviderProfile, RuntimeConfig


@pytest.fixture
def fake_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NVIDIA_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("NVIDIA_API_KEY", "fake-key")
    monkeypatch.setenv("NVIDIA_CHAT_MODEL", "fake/nvidia-model")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-key")
    monkeypatch.setenv("DEEPSEEK_CHAT_MODEL", "fake-deepseek-model")


def test_openai_compatible(sample_config: RuntimeConfig, fake_env: None) -> None:
    model = models.build("nvidia-catalog/chat", sample_config)
    assert isinstance(model, OpenAIChatModel)
    assert model.model_name == "fake/nvidia-model"
    assert model.base_url.startswith("http://127.0.0.1:9/v1")


def test_deepseek(sample_config: RuntimeConfig, fake_env: None) -> None:
    model = models.build("deepseek/chat", sample_config)
    assert isinstance(model, OpenAIChatModel)
    assert model.model_name == "fake-deepseek-model"
    assert model.system == "deepseek"


def test_test_adapter(sample_config: RuntimeConfig) -> None:
    assert isinstance(models.build("test/chat", sample_config), TestModel)


def test_unknown_adapter_lists_valid_names(sample_config: RuntimeConfig) -> None:
    sample_config.providers["odd"] = ProviderProfile.model_validate(
        {"id": "odd", "adapter": "carrier-pigeon", "access_class": "local",
         "models": [{"id": "x", "capabilities": ["chat"]}]}
    )
    with pytest.raises(ConfigError, match=r"valid adapters: \['deepseek', 'openai-compatible', "):
        models.build("odd/chat", sample_config)


def test_missing_model_id_env(sample_config: RuntimeConfig, fake_env: None,
                              monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NVIDIA_CHAT_MODEL")
    with pytest.raises(ConfigError, match="'NVIDIA_CHAT_MODEL'"):
        models.build("nvidia-catalog/chat", sample_config)


def test_openai_compatible_sends_only_its_own_key_to_its_own_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A keyless profile (a local server, say) does not send $OPENAI_API_KEY, and a profile
    with no base_url_env does not fall back to $OPENAI_BASE_URL or OpenAI's own URL."""
    monkeypatch.setenv("OPENAI_API_KEY", "fake-unrelated-openai-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:8/elsewhere")
    monkeypatch.setenv("LOCAL_BASE_URL", "http://127.0.0.1:9/v1")
    local = {
        "id": "local", "adapter": "openai-compatible", "base_url_env": "LOCAL_BASE_URL",
        "access_class": "local", "models": [{"id": "x", "capabilities": ["chat"]}],
    }
    cfg = RuntimeConfig(
        providers={"local": ProviderProfile.model_validate(local)}, tools={}, agents={}, modes={}
    )
    model = models.build("local/chat", cfg)
    assert isinstance(model, OpenAIChatModel)
    assert model.base_url.startswith("http://127.0.0.1:9/v1")
    assert model.client.api_key == "api-key-not-set"

    del local["base_url_env"]
    cfg.providers["local"] = ProviderProfile.model_validate(local)
    with pytest.raises(ConfigError, match="provider 'local' needs base_url_env"):
        models.build("local/chat", cfg)


@pytest.mark.parametrize("profile_ref", ["nvidia-catalog/chat", "deepseek/chat"])
def test_no_other_openai_setting_reaches_the_profile_host(
    sample_config: RuntimeConfig, fake_env: None, monkeypatch: pytest.MonkeyPatch, profile_ref: str
) -> None:
    """The OpenAI client would read these from the environment and send the account and
    project ids as headers on every request to the profile's (non-OpenAI) host."""
    monkeypatch.setenv("OPENAI_ORG_ID", "org-fake-ambient")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "proj_fake_ambient")
    monkeypatch.setenv("OPENAI_ADMIN_KEY", "fake-ambient-admin-key")
    monkeypatch.setenv("OPENAI_WEBHOOK_SECRET", "fake-ambient-webhook-secret")
    model = models.build(profile_ref, sample_config)
    assert isinstance(model, OpenAIChatModel)
    client = model.client
    assert (client.organization, client.project) == (None, None)
    assert (client.admin_api_key, client.webhook_secret) == (None, None)
    sent = {k: v for k, v in client.default_headers.items() if isinstance(v, str)}
    assert "OpenAI-Organization" not in sent
    assert "OpenAI-Project" not in sent
    assert "fake-ambient" not in repr(sent)


def _piece(text: str | None, finish: str | None = None) -> str:
    choice = {"index": 0, "delta": {"content": text} if text else {}, "finish_reason": finish}
    data = {
        "id": "1", "object": "chat.completion.chunk", "created": 1, "model": "x",
        "choices": [choice],
    }
    return f"data: {json.dumps(data)}\n\n"


async def test_a_streamed_answer_is_whole_or_asked_for_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[dict[str, Any]] = []
    whole = _piece("4") + _piece("2") + _piece(None, "stop") + "data: [DONE]\n\n"

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        body = _piece("4") if len(sent) < 3 else whole  # the first two break off
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    monkeypatch.setenv("LOCAL_BASE_URL", "http://127.0.0.1:9/v1")
    provider = ProviderProfile.model_validate({
        "id": "local", "adapter": "openai-compatible", "base_url_env": "LOCAL_BASE_URL",
        "access_class": "local", "models": [{"id": "x", "capabilities": ["chat"]}], "stream": True,
    })
    cfg = RuntimeConfig(providers={"local": provider}, tools={}, agents={}, modes={})
    model = models.build("local/chat", cfg)
    model.client._client = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    assert (await Agent(model).run("T")).output == "42"
    assert len(sent) == 3 and all(request["stream"] for request in sent)
    monkeypatch.setattr(models, "STREAM_TRIES", 1)
    sent.clear()
    with pytest.raises(ModelAPIError, match="finish_reason"):
        await Agent(model).run("T")
