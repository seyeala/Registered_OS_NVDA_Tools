"""WP2: config loader. WP13: mode budgets."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from agent_runtime import config
from agent_runtime.config import ConfigError

SAMPLE = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture
def cfg_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "config"
    shutil.copytree(SAMPLE, dest)
    return dest


def test_loads_sample_config() -> None:
    cfg = config.load(SAMPLE)
    assert "demo.assistant" in cfg.agents
    assert cfg.tools["demo.word_count"].status == "enabled"
    assert cfg.providers["nvidia-catalog"].credential_ref == "env://NVIDIA_API_KEY"
    assert cfg.mode("standard").pattern == "single"


def test_duplicate_id(cfg_dir: Path) -> None:
    tools = cfg_dir / "tools.yaml"
    tools.write_text(
        tools.read_text()
        + "  - {id: demo.word_count, kind: python, target: 'x:y', effects: read}\n"
    )
    with pytest.raises(ConfigError, match="duplicate tool id 'demo.word_count'"):
        config.load(cfg_dir)


def test_missing_tool_reference(cfg_dir: Path) -> None:
    agents = cfg_dir / "agents.yaml"
    agents.write_text(agents.read_text().replace("demo.add", "demo.nope"))
    with pytest.raises(ConfigError, match="agent 'demo.assistant' names unknown tool 'demo.nope'"):
        config.load(cfg_dir)


def test_missing_profile_reference(cfg_dir: Path) -> None:
    agents = cfg_dir / "agents.yaml"
    agents.write_text(agents.read_text().replace("test/chat", "ghost/chat"))
    with pytest.raises(ConfigError, match="unknown provider 'ghost'"):
        config.load(cfg_dir)


def test_pro_mode_loads() -> None:
    pro = config.load(SAMPLE).mode("pro")
    assert pro.pattern == "plan_execute_review"
    assert pro.status == "proposed"
    assert "review_rounds" in pro.overridable


def test_mode_role_names_unknown_agent(cfg_dir: Path) -> None:
    pro = cfg_dir / "modes" / "pro.v1.yaml"
    pro.write_text(pro.read_text().replace("agent: demo.planner", "agent: demo.ghost"))
    with pytest.raises(
        ConfigError, match="mode 'pro@1' role 'planner' names unknown agent 'demo.ghost'"
    ):
        config.load(cfg_dir)


def test_mode_role_agent_must_be_an_id(cfg_dir: Path) -> None:
    pro = cfg_dir / "modes" / "pro.v1.yaml"
    pro.write_text(pro.read_text().replace("agent: demo.planner", "agent: [demo.planner]"))
    with pytest.raises(
        ConfigError, match=r"mode 'pro@1' role 'planner': agent must be an agent id, got \["
    ):
        config.load(cfg_dir)


def test_invalid_field_is_readable(cfg_dir: Path) -> None:
    (cfg_dir / "modes" / "bad.v1.yaml").write_text("id: bad\n")
    with pytest.raises(ConfigError, match=r"ModeDef 'bad': pattern: Field required"):
        config.load(cfg_dir)


def test_unset_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_RT_TEST_UNSET", raising=False)
    with pytest.raises(ConfigError, match="'AGENT_RT_TEST_UNSET' is not set"):
        config.resolve_secret("env://AGENT_RT_TEST_UNSET")


def test_resolve_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_RT_TEST_KEY", "fake-value")
    assert config.resolve_secret("env://AGENT_RT_TEST_KEY") == "fake-value"
    with pytest.raises(ConfigError, match="expected 'env://NAME'"):
        config.resolve_secret("vault://x")


def test_a_key_pasted_into_credential_ref_is_caught_at_load_and_not_shown(cfg_dir: Path) -> None:
    providers = cfg_dir / "providers.yaml"
    pasted = "nvapi-FAKE-PASTED-SECRET"
    providers.write_text(providers.read_text().replace("env://NVIDIA_API_KEY", pasted))
    with pytest.raises(ConfigError) as err:
        config.load(cfg_dir)
    assert "provider 'nvidia-catalog': unsupported credential_ref; expected 'env://NAME'" in str(
        err.value
    )
    assert pasted not in str(err.value)
    with pytest.raises(ConfigError) as err:
        config.resolve_secret(pasted)
    assert pasted not in str(err.value)


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b"- {id: x, kind: python, target: 'x:y', effects: read}\n", "top level must be a mapping"),
        (b"just text\n", "top level must be a mapping"),
        (b"\xff\xfetools: []\n", "cannot read"),
    ],
    ids=["list", "scalar", "not-utf8"],
)
def test_unreadable_file_is_a_config_error_naming_it(
    cfg_dir: Path, content: bytes, problem: str
) -> None:
    tools = cfg_dir / "tools.yaml"
    tools.write_bytes(content)
    with pytest.raises(ConfigError, match=rf"tools\.yaml: {problem}"):
        config.load(cfg_dir)


def test_budget_keys_are_usage_limits_fields() -> None:
    """WP13: budgets use pydantic_ai UsageLimits field names."""
    assert {"request_limit", "tool_calls_limit", "total_tokens_limit"} <= set(config.BUDGET_KEYS)
    assert "count_tokens_before_request" not in config.BUDGET_KEYS  # a flag, not a budget


def test_sample_modes_have_budgets() -> None:
    cfg = config.load(SAMPLE)
    for name in ("standard", "pro"):
        budgets = cfg.mode(name).budgets
        assert budgets["request_limit"] > 0
        assert set(budgets) <= set(config.BUDGET_KEYS)


def test_unknown_budget_is_rejected(cfg_dir: Path) -> None:
    standard = cfg_dir / "modes" / "standard.v1.yaml"
    standard.write_text(standard.read_text().replace("request_limit:", "requests:"))
    with pytest.raises(
        ConfigError, match=r"mode 'standard@1' budgets\.requests: unknown budget; valid budgets"
    ):
        config.load(cfg_dir)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("-1", r"budgets\.request_limit: must be a number >= 0, got -1"),
        (".inf", r"budgets\.request_limit: must be a number >= 0, got inf"),
        ("2.5", r"budgets\.request_limit: must be a whole number, got 2\.5"),
    ],
)
def test_bad_budget_value_is_rejected(cfg_dir: Path, value: str, message: str) -> None:
    standard = cfg_dir / "modes" / "standard.v1.yaml"
    text = standard.read_text().replace("request_limit: 20", f"request_limit: {value}")
    standard.write_text(text)
    with pytest.raises(ConfigError, match=message):
        config.load(cfg_dir)


def test_cost_budget_may_be_fractional(cfg_dir: Path) -> None:
    standard = cfg_dir / "modes" / "standard.v1.yaml"
    text = standard.read_text().replace("budgets:\n", "budgets:\n  cost_limit: 0.25\n")
    standard.write_text(text)
    assert config.load(cfg_dir).mode("standard").budgets["cost_limit"] == 0.25


def test_overridable_budget_must_be_known(cfg_dir: Path) -> None:
    pro = cfg_dir / "modes" / "pro.v1.yaml"
    pro.write_text(pro.read_text().replace("[review_rounds,", "[review_rounds, budgets.money,"))
    with pytest.raises(
        ConfigError, match=r"mode 'pro@1' overridable 'budgets\.money' names unknown budget 'money'"
    ):
        config.load(cfg_dir)
