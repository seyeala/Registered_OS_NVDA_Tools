"""WP21: an agent entry may name ``output_schema``, a JSON Schema file (ADR-0011 layer 4)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.exceptions import OutputRetriesExceeded
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import agents, config, models, patterns
from agent_runtime.contracts import ConfigError, ModeDef, ResolvedRun, RuntimeConfig
from tests import scripted_models
from tests.conftest import SAMPLE_CONFIG, FakeEngine


def _config_with_schema(tmp_path: Path, schema: Any, name: str = "report.schema.json") -> Path:
    """A copy of the sample configuration whose ``demo.reviewer`` names ``name``."""
    root = tmp_path / "config"
    shutil.copytree(SAMPLE_CONFIG, root)
    if schema is not None:
        (root / name).write_text(schema if isinstance(schema, str) else json.dumps(schema))
    agents_yaml = root / "agents.yaml"
    text = agents_yaml.read_text()
    marker = "  - id: demo.reviewer\n"
    assert marker in text
    agents_yaml.write_text(text.replace(marker, f"{marker}    output_schema: {name}\n"))
    return root


def test_the_schema_file_is_loaded_with_the_configuration(tmp_path: Path) -> None:
    cfg = config.load(_config_with_schema(tmp_path, scripted_models.REPORT_SCHEMA))
    assert cfg.agents["demo.reviewer"].output_schema == "report.schema.json"
    assert cfg.output_schemas == {"demo.reviewer": scripted_models.REPORT_SCHEMA}


@pytest.mark.parametrize(
    "schema,name,message",
    [
        (None, "report.schema.json", "cannot be read"),
        ("{not json", "report.schema.json", "is not valid JSON"),
        ({"type": "array"}, "report.schema.json", "object"),
        ({"type": "object", "properties": {"a": {"type": "nope"}}}, "report.schema.json",
         "invalid JSON schema"),
        (scripted_models.REPORT_SCHEMA, "../outside.json", "outside the config directory"),
        ("[]", "report.schema.json", "must be a JSON object"),
        ("3", "report.schema.json", "must be a JSON object"),
        ('{"type": "object", "properties": {"a": {"maximum": NaN}}}', "report.schema.json",
         "NaN is not JSON"),
        ({"type": "object", "properties": {"c": {"$ref": "#"}}}, "report.schema.json",
         "KeyError"),
        ({"type": "object", "properties": {"p": {"$ref": "#/$defs/missing"}}},
         "report.schema.json", "KeyError"),
        ({"type": "object", "properties": {"p": {"$ref": "https://example.com/s.json"}}},
         "report.schema.json", "must point inside the schema"),
    ],
)
def test_a_bad_schema_file_is_a_config_error(
    tmp_path: Path, schema: Any, name: str, message: str
) -> None:
    root = _config_with_schema(tmp_path, schema, name)
    with pytest.raises(
        ConfigError, match=f"agent 'demo.reviewer': output_schema .*{re.escape(message)}"
    ):
        config.load(root)


def test_an_agent_whose_schema_was_not_loaded_is_refused(sample_config: RuntimeConfig) -> None:
    defn = sample_config.agents["demo.reviewer"].model_copy(update={"output_schema": "x.json"})
    with pytest.raises(ConfigError, match="was not loaded"):
        agents.build(defn, sample_config, FakeEngine())


def _answer(report: dict[str, Any]) -> FunctionModel:
    """A model that answers with ``report`` every time it is asked; records its calls."""
    calls: list[list[ModelMessage]] = []

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls.append(messages)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, report)])

    model = FunctionModel(respond)
    model.calls = calls  # type: ignore[attr-defined]
    return model


async def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, model: FunctionModel
) -> str:
    cfg = config.load(_config_with_schema(tmp_path, scripted_models.REPORT_SCHEMA))
    monkeypatch.setitem(models._ADAPTERS, "test", lambda p, e: model)
    built = agents.build(cfg.agents["demo.reviewer"], cfg, FakeEngine())
    mode = ModeDef(id="m", pattern="single")
    run = ResolvedRun(agent=cfg.agents["demo.reviewer"], mode=mode, params={}, input="review")
    output, _ = await patterns.execute(run, lambda _id: built)
    return output


async def test_an_invalid_object_is_retried_then_fails_with_the_schema_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Done when (1/2); the other half, through the engine, is in
    tests/integration/test_structured_output.py."""
    model = _answer({"verdict": "MAYBE", "extra": 1})
    with pytest.raises(OutputRetriesExceeded) as caught:
        await _run(tmp_path, monkeypatch, model)
    calls = model.calls  # type: ignore[attr-defined]
    assert len(calls) == 2  # Pydantic AI sent the output back once
    # The retry goes back as the output tool's result, marked "retried" (Pydantic AI 2.x).
    [retry] = [p for p in calls[1][-1].parts if isinstance(p, ToolReturnPart)]
    assert retry.outcome == "retried"
    assert "'MAYBE' is not one of ['APPROVE', 'REVISE']" in retry.model_response_str()
    message = str(caught.value)
    assert message.startswith("Exceeded maximum output retries (1); last error: ")
    assert "'findings' is a required property" in message
    assert "Additional properties are not allowed ('extra' was unexpected)" in message
    assert isinstance(caught.value.__cause__, OutputRetriesExceeded)


async def test_a_valid_object_is_returned_as_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = {"verdict": "REVISE", "findings": ["add a test"]}
    output = await _run(tmp_path, monkeypatch, _answer(report))
    assert json.loads(output) == report


async def test_agents_without_a_schema_still_return_text(sample_config: RuntimeConfig) -> None:
    built = agents.build(sample_config.agents["demo.planner"], sample_config, FakeEngine())
    assert built.output_type is str


async def test_the_schema_error_in_the_message_is_capped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The validation messages quote the model's output; a long one is cut."""
    model = _answer({"verdict": "x" * 50_000, "findings": []})
    with pytest.raises(OutputRetriesExceeded) as caught:
        await _run(tmp_path, monkeypatch, model)
    message = str(caught.value)
    assert len(message) < patterns.MAX_ERROR_DETAIL + 200
    assert message.endswith("more characters]")
