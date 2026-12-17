"""WP11: mode selection and override resolution. WP13: budgets and max_minutes."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from agent_runtime import modes
from agent_runtime.contracts import (
    ConfigError,
    ModeDef,
    ResolvedRun,
    RuntimeConfig,
    TaskRequest,
)


def resolve(cfg: RuntimeConfig, mode: str = "pro", **overrides: Any) -> ResolvedRun:
    request = TaskRequest(agent="demo.assistant", input="x", mode=mode, overrides=overrides)
    return modes.resolve(request, cfg)


def with_mode(cfg: RuntimeConfig, mode: ModeDef) -> RuntimeConfig:
    cfg.modes[f"{mode.id}@{mode.version}"] = mode
    return cfg


def test_standard_and_pro_resolve(sample_config: RuntimeConfig) -> None:
    standard = resolve(sample_config, mode="standard")
    assert modes.label(standard) == "standard@1"
    assert standard.mode.pattern == "single"

    pro = resolve(sample_config)
    assert modes.label(pro) == "pro@1"
    assert pro.mode.pattern == "plan_execute_review"
    assert pro.params == {}


def test_pinned_version(sample_config: RuntimeConfig) -> None:
    with_mode(sample_config, ModeDef(id="pro", version=2, pattern="single"))
    assert modes.label(resolve(sample_config)) == "pro@2"  # unpinned: highest version
    assert modes.label(resolve(sample_config, mode="pro@1")) == "pro@1"


@pytest.mark.parametrize(
    "ref,message",
    [
        ("pro@9", "unknown mode"),
        ("pro@x", "whole number"),
        ("pro@\u00b2", "whole number"),  # superscript two: str.isdigit() accepts it, int() not
        ("pro@\u0663", "whole number"),  # Arabic-Indic three: ASCII digits only
    ],
)
def test_bad_mode_reference(sample_config: RuntimeConfig, ref: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        resolve(sample_config, mode=ref)


def test_param_override_goes_to_params(sample_config: RuntimeConfig) -> None:
    run = resolve(sample_config, review_rounds=3)
    assert run.params == {"review_rounds": 3}
    assert run.mode == sample_config.mode("pro")


def test_role_override_changes_a_copy_of_the_mode(sample_config: RuntimeConfig) -> None:
    run = resolve(sample_config, **{"roles.reviewer.agent": "demo.planner"})
    assert run.mode.roles["reviewer"] == {"agent": "demo.planner", "rounds": 1, "max_rounds": 3}
    assert run.params == {}
    assert sample_config.mode("pro").roles["reviewer"]["agent"] == "demo.reviewer"  # unchanged


@pytest.mark.parametrize(
    "key",
    [
        "roles.planner.agent",  # not listed
        "roles.reviewer",  # a prefix of an allowed path is not allowed
        "roles.reviewer.agent.extra",  # nor is a path below one
        "pattern",
        "budgets.request_limit",
    ],
)
def test_disallowed_override_is_rejected(sample_config: RuntimeConfig, key: str) -> None:
    with pytest.raises(ConfigError) as err:
        resolve(sample_config, **{key: "demo.planner"})
    message = str(err.value)
    assert f"mode 'pro@1' does not allow overriding {key!r}" in message
    assert "allowed: ['review_rounds', 'roles.reviewer.agent']" in message


def test_standard_allows_no_overrides(sample_config: RuntimeConfig) -> None:
    with pytest.raises(ConfigError, match=r"'review_rounds'.*allowed: \[\]"):
        resolve(sample_config, mode="standard", review_rounds=2)


def test_role_override_must_name_a_known_agent(sample_config: RuntimeConfig) -> None:
    with pytest.raises(ConfigError, match="role 'reviewer' names unknown agent 'ghost'"):
        resolve(sample_config, **{"roles.reviewer.agent": "ghost"})


@pytest.mark.parametrize("value", [None, "", 5, ["demo.planner"], {"id": "demo.planner"}])
def test_role_override_must_be_an_agent_id(sample_config: RuntimeConfig, value: Any) -> None:
    with pytest.raises(ConfigError, match="role 'reviewer': agent must be an agent id"):
        resolve(sample_config, **{"roles.reviewer.agent": value})


def test_role_override_may_not_widen_the_tool_set(sample_config: RuntimeConfig) -> None:
    # demo.planner has no tools; demo.assistant has three.
    request = TaskRequest(
        agent="demo.planner",
        input="x",
        mode="pro",
        overrides={"roles.reviewer.agent": "demo.assistant"},
    )
    with pytest.raises(ConfigError) as err:
        modes.resolve(request, sample_config)
    assert "role 'reviewer' agent 'demo.assistant' has tools" in str(err.value)
    assert "never widen" in str(err.value)

    # The same reviewer is fine when the task's agent has those tools.
    run = resolve(sample_config, **{"roles.reviewer.agent": "demo.assistant"})
    assert run.mode.roles["reviewer"]["agent"] == "demo.assistant"


def test_mode_role_may_not_widen_the_tool_set(sample_config: RuntimeConfig) -> None:
    mode = ModeDef(id="m", pattern="single", roles={"helper": {"agent": "demo.assistant"}})
    cfg = with_mode(sample_config, mode)
    with pytest.raises(ConfigError, match="never widen"):
        modes.resolve(TaskRequest(agent="demo.planner", input="x", mode="m"), cfg)
    # Narrowing is fine: pro's planner and reviewer have no tools.
    assert modes.label(resolve(cfg, mode="pro")) == "pro@1"


def test_override_can_add_a_role(sample_config: RuntimeConfig) -> None:
    mode = ModeDef(id="m", pattern="single", overridable=["roles.executor.agent"])
    cfg = with_mode(sample_config, mode)
    run = resolve(cfg, mode="m", **{"roles.executor.agent": "demo.planner"})
    assert run.mode.roles == {"executor": {"agent": "demo.planner"}}


def test_budget_override(sample_config: RuntimeConfig) -> None:
    limit = "budgets.request_limit"
    mode = ModeDef(id="m", pattern="single", budgets={"request_limit": 5}, overridable=[limit])
    cfg = with_mode(sample_config, mode)
    assert resolve(cfg, mode="m", **{limit: 2}).mode.budgets == {"request_limit": 2}
    with pytest.raises(ConfigError, match=r"invalid override for mode 'm@1': budgets\.request_l"):
        resolve(cfg, mode="m", **{limit: "lots"})


def test_unknown_agent(sample_config: RuntimeConfig) -> None:
    with pytest.raises(ConfigError, match="unknown agent 'ghost'"):
        modes.resolve(TaskRequest(agent="ghost", input="x"), sample_config)


def test_budget_override_must_be_a_valid_budget(sample_config: RuntimeConfig) -> None:
    """WP13: an overridden budget is checked like a loaded one."""
    limit = "budgets.request_limit"
    mode = ModeDef(id="m", pattern="single", budgets={"request_limit": 5}, overridable=[limit])
    cfg = with_mode(sample_config, mode)
    with pytest.raises(ConfigError, match=r"invalid budgets for mode 'm@1': .*must be a whole"):
        resolve(cfg, mode="m", **{limit: 2.5})
    with pytest.raises(ConfigError, match=r"budgets\.request_limit: must be a number >= 0"):
        resolve(cfg, mode="m", **{limit: -1})


def test_usage_limits(sample_config: RuntimeConfig) -> None:
    """WP13: budgets become the task's UsageLimits; no budgets means no limits object."""
    mode = ModeDef(
        id="m", pattern="single", budgets={"request_limit": 3, "cost_limit": 0.1}
    )
    limits = modes.usage_limits(resolve(with_mode(sample_config, mode), mode="m"))
    assert limits is not None
    assert limits.request_limit == 3
    assert isinstance(limits.request_limit, int)
    assert limits.cost_limit == Decimal("0.1")
    assert limits.tool_calls_limit is None  # left out: UsageLimits' default

    bare = with_mode(sample_config, ModeDef(id="bare", pattern="single"))
    assert modes.usage_limits(resolve(bare, mode="bare")) is None

    standard = modes.usage_limits(resolve(sample_config, mode="standard"))
    assert standard is not None
    assert standard.request_limit == sample_config.mode("standard").budgets["request_limit"]


def test_max_minutes_is_copied(sample_config: RuntimeConfig) -> None:
    request = TaskRequest(agent="demo.assistant", input="x", max_minutes=5)
    assert modes.resolve(request, sample_config).max_minutes == 5
    assert resolve(sample_config, mode="standard").max_minutes is None


@pytest.mark.parametrize("value", [0, -3])
def test_max_minutes_must_be_positive(sample_config: RuntimeConfig, value: int) -> None:
    request = TaskRequest(agent="demo.assistant", input="x", max_minutes=value)
    with pytest.raises(ConfigError, match=r"max_minutes must be a whole number >= 1"):
        modes.resolve(request, sample_config)
