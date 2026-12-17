"""WP2: config loader."""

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
