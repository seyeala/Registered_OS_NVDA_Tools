"""ADR-0012: a role's own endpoint, set by the mode or chosen per task."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_runtime import agents, config, modes, patterns
from agent_runtime.contracts import (
    ConfigError,
    GateSettings,
    ModeDef,
    RuntimeConfig,
    StepDef,
    TaskRequest,
)
from tests import scripted_models
from tests.conftest import SAMPLE_CONFIG, FakeEngine

REVIEWER = "roles.reviewer.model_profile"


@pytest.fixture
def cfg(sample_config: RuntimeConfig) -> RuntimeConfig:
    """Scripted agents; ``pro`` lets a task choose ``other/approver`` for its reviewer."""
    cfg = scripted_models.scripted_config(sample_config)
    cfg.providers["other"] = cfg.providers["scripted"].model_copy(update={"id": "other"})
    pro = cfg.mode("pro")
    cfg.modes["pro@1"] = pro.model_copy(
        update={"endpoints": ["other/approver"], "overridable": [*pro.overridable, REVIEWER]}
    )
    return cfg


async def run(cfg: RuntimeConfig, mode: str, used: patterns.AgentsUsed, **overrides: Any) -> str:
    request = TaskRequest(agent="demo.assistant", input="x", mode=mode, overrides=overrides)
    factory = patterns.agent_factory(cfg, FakeEngine())
    return (await patterns.execute(modes.resolve(request, cfg), factory, agents_used=used))[0]


async def test_task_chooses_a_listed_endpoint(cfg: RuntimeConfig) -> None:
    used: patterns.AgentsUsed = {}
    assert await run(cfg, "pro", used) == "draft v2"  # the reviewer's own model is picky
    assert "demo.reviewer" in used
    used = {}
    assert await run(cfg, "pro", used, **{REVIEWER: "other/approver"}) == "draft v1"
    assert list(used) == ["demo.planner", "demo.assistant", "demo.reviewer[other/approver]"]


@pytest.mark.parametrize("profile", ["scripted/approver", "ghost/chat", "", 5, ["other/approver"]])
def test_unlisted_endpoint_is_refused_at_submission(cfg: RuntimeConfig, profile: Any) -> None:
    request = TaskRequest(
        agent="demo.assistant", input="x", mode="pro", overrides={REVIEWER: profile}
    )
    with pytest.raises(ConfigError, match=r"may not run agent 'demo.reviewer' on model profile"):
        modes.resolve(request, cfg)


async def test_mode_sets_the_executors_endpoint_for_any_task_agent(cfg: RuntimeConfig) -> None:
    roles = {"executor": {"model_profile": "other/approver"}}
    cfg.modes["fast@1"] = ModeDef(id="fast", pattern="single", roles=roles)
    used: patterns.AgentsUsed = {}
    assert await run(cfg, "fast", used) == "**APPROVE**"
    assert list(used) == ["demo.assistant[other/approver]"]


async def test_checker_and_step_endpoints(cfg: RuntimeConfig) -> None:
    gate = GateSettings(checker="demo.reviewer", checker_model_profile="other/verifier")
    cfg.modes["ev@1"] = ModeDef(id="ev", pattern="execute_verify", gate=gate)
    step = StepDef(id="a", agent="demo.assistant", model_profile="other/approver", gate=gate)
    cfg.modes["wf@1"] = ModeDef(id="wf", pattern="workflow", steps=[step])
    used: patterns.AgentsUsed = {}
    assert await run(cfg, "ev", used) == "draft v1"
    assert await run(cfg, "wf", used) == "**APPROVE**"
    assert list(used) == [
        "demo.assistant",
        "demo.reviewer[other/verifier]",
        "demo.assistant[other/approver]",
    ]


def test_an_agents_own_endpoint_is_not_built_twice(cfg: RuntimeConfig) -> None:
    pro = cfg.mode("pro")
    cfg.modes["pro@1"] = pro.model_copy(update={"endpoints": ["scripted/picky"]})
    built = agents.build_all(cfg, FakeEngine())
    assert built["demo.reviewer[scripted/picky]"] is built["demo.reviewer"]


def test_choosing_agent_and_endpoint_together(cfg: RuntimeConfig) -> None:
    # pro lets a task replace the reviewer agent too, so every agent has the variant.
    overrides = {"roles.reviewer.agent": "test.approver", REVIEWER: "other/approver"}
    request = TaskRequest(agent="demo.assistant", input="x", mode="pro", overrides=overrides)
    assert modes.resolve(request, cfg).mode.roles["reviewer"]["agent"] == "test.approver"


def test_load_checks_the_profiles_a_mode_names(tmp_path: Path) -> None:
    for name in ("providers.yaml", "tools.yaml", "agents.yaml"):
        (tmp_path / name).write_text((SAMPLE_CONFIG / name).read_text())
    (tmp_path / "modes").mkdir()
    (tmp_path / "modes" / "m.yaml").write_text(
        "id: m\npattern: single\nendpoints: [ghost/chat]\n"
        "roles: {executor: {model_profile: test/nope}, helper: {model_profile: 5}}\n"
    )
    with pytest.raises(ConfigError) as err:
        config.load(tmp_path)
    message = str(err.value)
    assert "mode 'm@1' endpoints: model_profile 'ghost/chat' names unknown provider" in message
    assert "mode 'm@1' role 'executor': provider 'test' has no model with capability" in message
    assert "mode 'm@1' role 'helper': model_profile must be text, got 5" in message
