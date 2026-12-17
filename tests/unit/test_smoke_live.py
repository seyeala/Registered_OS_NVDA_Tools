"""WP9: the live provider check's verdict, run offline on a scripted model. The check passes
only when the final answer states both tool results."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import models
from agent_runtime.contracts import ModelEntry, ProviderProfile, RuntimeConfig


def _load_script() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "scripts" / "smoke_live.py"
    spec = importlib.util.spec_from_file_location("smoke_live", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke = _load_script()


def answering(final: str) -> FunctionModel:
    """Calls add(17, 25) and word_count on the prompt's text as asked, then answers ``final``."""

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        turn = sum(isinstance(m, ModelResponse) for m in messages)
        if turn == 0:
            return ModelResponse(parts=[ToolCallPart("add", {"a": 17, "b": 25})])
        if turn == 1:
            text = "the quick brown fox jumps"
            return ModelResponse(parts=[ToolCallPart("word_count", {"text": text})])
        return ModelResponse(parts=[TextPart(final)])

    return FunctionModel(respond)


@models.register("smoke-scripted")
def _scripted(provider: ProviderProfile, entry: ModelEntry) -> FunctionModel:
    return answering(entry.id or "")


@pytest.mark.parametrize(
    ("final", "verdict"),
    [
        ("17 + 25 = 42, and the phrase has 5 words.", "PASS"),
        ("The sum is 42; the text has five words.", "PASS"),
        ("17 + 25 = 42, and the phrase has 4 words.", "FAIL"),  # the 5 is only in 25
        ("The phrase has 5 words.", "FAIL"),
    ],
)
async def test_final_answer_must_state_both_results(
    sample_config: RuntimeConfig, final: str, verdict: str
) -> None:
    provider = ProviderProfile(
        id="scripted",
        adapter="smoke-scripted",
        access_class="local",
        models=[ModelEntry(id=final, capabilities=["chat"])],
    )
    sample_config.providers["scripted"] = provider
    got, detail = await smoke.check("scripted", sample_config)
    assert got == verdict, detail
    if verdict == "FAIL":
        assert detail == "final answer does not contain both results"
