"""ADR-0012: skills, folders of instructions an agent reads when it needs them."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import agents, config, modes, patterns
from agent_runtime.contracts import ConfigError, RuntimeConfig, SkillDef, TaskRequest
from agent_runtime.tools import skills
from tests import scripted_models
from tests.conftest import SAMPLE_CONFIG, FakeEngine


@pytest.fixture
def skill(tmp_path: Path) -> SkillDef:
    folder = tmp_path / "style"
    (folder / "refs").mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\ndescription: d\n---\nBe brief.")
    (folder / "refs" / "a.txt").write_text("reference a")
    (folder / "image.bin").write_bytes(b"\xff\xfe\x00")
    (tmp_path / "secret.txt").write_text("secret")
    (folder / "link.txt").symlink_to(tmp_path / "secret.txt")
    return SkillDef(id="style", description="d", path=str(folder))


def test_reads_the_skill_and_its_files(skill: SkillDef) -> None:
    read = skills.make_reader({"style": skill})
    assert "Be brief." in read("style")
    assert read("style", "refs/a.txt") == "reference a"
    assert read("ghost") == "error: no skill 'ghost'; your skills: ['style']"
    assert "its files: ['SKILL.md'" in read("style", "nope.md")
    assert read("style", "image.bin").endswith("cannot be read as text")


@pytest.mark.parametrize("file", ["../secret.txt", "link.txt", "/etc/hostname", "refs", "\x00"])
def test_nothing_outside_the_folder_is_read(skill: SkillDef, file: str) -> None:
    assert skills.make_reader({"style": skill})("style", file).startswith("error:")


def test_long_files_are_read_in_parts(skill: SkillDef, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(skills, "MAX_CHARS", 6)
    read = skills.make_reader({"style": skill})
    assert read("style", "refs/a.txt") == "refere\n[5 more characters; offset=6]"
    assert read("style", "refs/a.txt", 6) == "nce a"


@pytest.mark.parametrize("mode", ["standard", "pro"])
async def test_an_agent_uses_its_skill_in_every_mode(
    sample_config: RuntimeConfig, skill: SkillDef, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def writer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        if returns:
            return ModelResponse(parts=[TextPart(str(returns[-1].content))])
        seen.append(info.instructions or "")
        return ModelResponse(parts=[ToolCallPart("read_skill", {"skill": "style"})])

    monkeypatch.setitem(scripted_models.SCRIPTS, "writer", writer)
    cfg = scripted_models.scripted_config(sample_config)
    cfg.skills["style"] = skill
    cfg.agents["demo.assistant"] = cfg.agents["demo.assistant"].model_copy(
        update={"skills": ["style"]}
    )
    overrides = {"review_rounds": 0} if mode == "pro" else {}
    request = TaskRequest(agent="demo.assistant", input="x", mode=mode, overrides=overrides)
    factory = patterns.agent_factory(cfg, FakeEngine())
    output, _ = await patterns.execute(modes.resolve(request, cfg), factory)
    assert "Be brief." in output
    assert "- style: d" in seen[0]


def test_agent_without_skills_gets_no_tool(sample_config: RuntimeConfig) -> None:
    cfg = scripted_models.scripted_config(sample_config)
    names: list[str] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        names.extend(tool.name for tool in info.function_tools)
        return ModelResponse(parts=[TextPart("ok")])

    agent = agents.build(cfg.agents["demo.assistant"], cfg, FakeEngine())
    with agent.override(model=FunctionModel(model)):
        agent.run_sync("x")
    assert names == []


def test_sample_skill_loads(sample_config: RuntimeConfig) -> None:
    assert sample_config.skills["report-style"].description.startswith("How to write")


def test_load_reports_bad_skills(tmp_path: Path) -> None:
    for name in ("providers.yaml", "tools.yaml"):
        (tmp_path / name).write_text((SAMPLE_CONFIG / name).read_text())
    (tmp_path / "agents.yaml").write_text(
        "agents: [{id: a, instructions: x, model_profile: test/chat, skills: [ghost]}]"
    )
    for name, text in (("empty", None), ("bare", "no front matter"), ("bad", "---\na: [\n---\n")):
        (tmp_path / "skills" / name).mkdir(parents=True)
        if text is not None:
            (tmp_path / "skills" / name / "SKILL.md").write_text(text)
    with pytest.raises(ConfigError) as err:
        config.load(tmp_path)
    message = str(err.value)
    assert "agent 'a' names unknown skill 'ghost'" in message
    assert "skill 'empty': cannot read SKILL.md: FileNotFoundError" in message
    assert "skill 'bare': SKILL.md front matter needs a description" in message
    assert "skill 'bad': cannot read SKILL.md" in message
