"""WP22: the verifier gate (pattern ``execute_verify``, ``patterns.gate``), without an engine."""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import Agent
from pydantic_ai.models.function import FunctionModel

from agent_runtime import config, patterns
from agent_runtime.contracts import (
    AgentDef,
    ConfigError,
    GateCheck,
    GateSettings,
    ModeDef,
    ResolvedRun,
    RuntimeConfig,
    ToolEntry,
)
from agent_runtime.patterns import gate
from agent_runtime.patterns.execute_verify import MAX_FAILURE_CHARS, GateFailed
from tests import gate_hooks, scripted_models

TASK = AgentDef(id="t.exec", instructions="x", model_profile="scripted/fixer")
PY = sys.executable


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    gate_hooks.reset()
    scripted_models.CALLS.clear()
    yield
    gate_hooks.reset()
    scripted_models.CALLS.clear()


def _agents(checker: str | None = None) -> Any:
    built = {"t.exec": Agent(FunctionModel(scripted_models.fixer), name="t_exec")}
    if checker is not None:
        script = scripted_models.SCRIPTS[checker]
        built["t.check"] = Agent(FunctionModel(script), name="t_check")
    return built.__getitem__


def _run(settings: GateSettings, roles: dict[str, Any] | None = None) -> ResolvedRun:
    mode = ModeDef(id="verify", pattern="execute_verify", gate=settings, roles=roles or {})
    return ResolvedRun(agent=TASK, mode=mode, params={}, input="Do the task.")


def _execute(run: ResolvedRun, checker: str | None = None, **kwargs: Any) -> str:
    output, _ = asyncio.run(patterns.execute(run, _agents(checker), **kwargs))
    return output


NEEDS_V2 = GateCheck(id="v2", call="tests.gate_hooks:needs_v2")
COMMIT = "tests.gate_hooks:commit"


def test_a_failed_check_is_revised_then_committed_once() -> None:
    run = _run(GateSettings(checks=[NEEDS_V2], commit=COMMIT))
    assert _execute(run, task_id="task-1") == "result v2"
    assert gate_hooks.CHECKED == ["result v1", "result v2"]
    assert gate_hooks.COMMITS == ["task-1"]
    assert scripted_models.CALLS == ["fixer", "fixer"]


def test_the_executor_sees_the_failed_check_report() -> None:
    prompts: list[str] = []

    def executor(messages: Any, info: Any) -> Any:
        prompts.append(scripted_models.last_prompt(messages))
        return scripted_models.fixer(messages, info)

    built = {"t.exec": Agent(FunctionModel(executor), name="t_exec")}
    asyncio.run(patterns.execute(_run(GateSettings(checks=[NEEDS_V2])), built.__getitem__))
    assert "[v2] FAILED" in prompts[1]
    assert "v1 is not accepted" in prompts[1]


def test_checks_pass_then_the_checker_approves() -> None:
    run = _run(GateSettings(checks=[NEEDS_V2], checker="t.check", commit=COMMIT))
    assert _execute(run, checker="verifier") == "result v2"
    # The checker runs only once the checks pass.
    assert scripted_models.CALLS == ["fixer", "fixer", "verifier"]
    assert gate_hooks.COMMITS == [None]  # no engine, so no task id


def test_a_checker_that_never_approves_ends_the_task_with_its_findings() -> None:
    run = _run(GateSettings(checker="t.check", max_retries=2, commit=COMMIT))
    with pytest.raises(GateFailed) as failed:
        _execute(run, checker="strict")
    assert "did not approve after 2 retries" in str(failed.value)
    assert scripted_models.FINDING in str(failed.value)
    assert scripted_models.CALLS == ["fixer", "strict"] * 3
    assert gate_hooks.COMMITS == []


def test_escalate_ends_the_task_without_a_revision_or_commit() -> None:
    run = _run(GateSettings(checker="t.check", max_retries=3, commit=COMMIT))
    with pytest.raises(GateFailed, match="escalated") as failed:
        _execute(run, checker="escalator")
    assert scripted_models.FINDING in str(failed.value)
    assert scripted_models.CALLS == ["fixer", "escalator"]
    assert gate_hooks.COMMITS == []


def test_checks_that_never_pass_never_reach_the_checker_or_the_commit() -> None:
    always = GateCheck(id="never", call="tests.gate_hooks:always_fails")
    run = _run(GateSettings(checks=[always], checker="t.check", max_retries=1, commit=COMMIT))
    with pytest.raises(GateFailed) as failed:
        _execute(run, checker="verifier")
    assert "never good enough" in str(failed.value)
    assert scripted_models.CALLS == ["fixer", "fixer"]
    assert gate_hooks.COMMITS == []


def test_max_retries_zero_fails_on_the_first_rejection() -> None:
    run = _run(GateSettings(checks=[NEEDS_V2], max_retries=0, commit=COMMIT))
    with pytest.raises(GateFailed, match="after 0 retries"):
        _execute(run)
    assert scripted_models.CALLS == ["fixer"]
    assert gate_hooks.COMMITS == []


def test_a_gate_without_checks_or_checker_approves() -> None:
    assert _execute(_run(GateSettings(commit=COMMIT)), task_id="t") == "result v1"
    assert gate_hooks.COMMITS == ["t"]


def test_roles_executor_replaces_the_task_agent() -> None:
    built = {"other": Agent(FunctionModel(scripted_models.fixer), name="other")}
    run = _run(GateSettings(), roles={"executor": {"agent": "other"}})
    output, _ = asyncio.run(patterns.execute(run, built.__getitem__))
    assert output == "result v1"


def test_the_engine_step_runs_every_check_and_the_commit() -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    async def step(kind: str, spec: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        seen.append((kind, payload))
        return await gate.run_step(kind, spec, payload)

    run = _run(GateSettings(checks=[NEEDS_V2], commit=COMMIT))
    _execute(run, step=step, task_id="task-9")
    assert [kind for kind, _ in seen] == ["check", "check", "commit"]
    assert all(payload["task_id"] == "task-9" for _, payload in seen)
    assert seen[-1][1] == {"input": "Do the task.", "output": "result v2", "task_id": "task-9"}


def test_the_failure_message_is_capped() -> None:
    long = GateCheck(id="long", command=[PY, "-c", "print('x' * 20000); raise SystemExit(1)"])
    with pytest.raises(GateFailed) as failed:
        _execute(_run(GateSettings(checks=[long], max_retries=0)))
    assert len(str(failed.value)) < MAX_FAILURE_CHARS + 100


@pytest.mark.parametrize("field", ["commit", "check"])
def test_check_refuses_a_callable_that_does_not_import(field: str) -> None:
    missing = "tests.gate_hooks:no_such_function"
    if field == "commit":
        settings = GateSettings(commit=missing)
    else:
        settings = GateSettings(checks=[GateCheck(id="c", call=missing)])
    with pytest.raises(ConfigError, match="cannot be imported"):
        patterns.check(_run(settings))
    patterns.check(_run(GateSettings(checks=[NEEDS_V2], commit=COMMIT)))  # these import


def test_check_refuses_a_mode_without_a_gate() -> None:
    run = ResolvedRun(
        agent=TASK, mode=ModeDef(id="m", pattern="execute_verify"), params={}, input="x"
    )
    with pytest.raises(ConfigError, match="needs a gate"):
        patterns.check(run)


# -- gate.run_step ---------------------------------------------------------------------


def _check(check: GateCheck, output: str = "out", cwd_env: str | None = None) -> dict[str, Any]:
    spec = {"check": check.model_dump(), "cwd_env": cwd_env}
    return asyncio.run(gate.run_step("check", spec, {"input": "i", "output": output}))


def test_a_command_gets_the_output_on_stdin_and_passes_on_exit_zero() -> None:
    code = "import sys; sys.exit(0 if sys.stdin.read() == 'good' else 3)"
    command = GateCheck(id="c", command=[PY, "-c", code])
    assert _check(command, "good")["passed"] is True
    failed = _check(command, "bad")
    assert failed["passed"] is False
    assert "FAILED (exit 3)" in failed["report"]


def test_a_command_runs_in_the_cwd_env_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GATE_TEST_DIR", str(tmp_path))
    command = GateCheck(id="c", command=[PY, "-c", "import os; print(os.getcwd())"])
    result = _check(command, cwd_env="GATE_TEST_DIR")
    assert Path(result["report"].strip()) == tmp_path.resolve()
    monkeypatch.delenv("GATE_TEST_DIR")
    with pytest.raises(ConfigError, match="GATE_TEST_DIR is unset"):
        _check(command, cwd_env="GATE_TEST_DIR")


def test_a_command_that_cannot_start_or_runs_too_long_fails() -> None:
    missing = _check(GateCheck(id="c", command=["/nonexistent/gate-check"]))
    assert missing["passed"] is False
    assert "could not start" in missing["report"]
    slow = GateCheck(id="c", command=[PY, "-c", "import time; time.sleep(30)"], timeout_seconds=1)
    result = _check(slow)
    assert result["passed"] is False
    assert "ran past 1 s" in result["report"]


def test_a_timeout_stops_the_children_of_the_command_too() -> None:
    # The shell's child holds the output pipe; without stopping the group the step would wait
    # for it.
    started = time.monotonic()
    slow = GateCheck(id="c", command=["bash", "-c", "sleep 30; true"], timeout_seconds=1)
    result = _check(slow)
    assert time.monotonic() - started < 10
    assert "ran past 1 s" in result["report"]


def test_a_command_that_leaves_a_child_running_still_finishes() -> None:
    started = time.monotonic()
    leaves = GateCheck(id="c", command=["bash", "-c", "echo done; (sleep 30 &); exit 0"])
    result = _check(leaves)
    assert time.monotonic() - started < 10
    assert result == {"passed": True, "report": "done\n"}


def test_a_long_report_keeps_its_end() -> None:
    code = "print('start' + 'x' * 200000 + 'END')"
    report = _check(GateCheck(id="c", command=[PY, "-c", code]))["report"]
    assert report.rstrip().endswith("END")
    assert report.startswith("...[196009 characters cut]")  # 200009 characters, 4000 kept
    assert len(report) < gate.MAX_REPORT_CHARS + 100


def test_a_sync_callable_does_not_block_the_event_loop() -> None:
    async def main() -> list[str]:
        ticks: list[str] = []

        async def ticker() -> None:
            while True:
                ticks.append("tick")
                await asyncio.sleep(0.05)

        task = asyncio.create_task(ticker())
        spec = {"check": GateCheck(id="c", call="tests.gate_hooks:slow_pass").model_dump()}
        await gate.run_step("check", spec, {"input": "i", "output": "o"})
        task.cancel()
        return ticks

    assert len(asyncio.run(main())) >= 5  # slow_pass sleeps 0.5 s


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("tests.gate_hooks:missing", "cannot be imported"),
        ("tests.no_such_module:f", "cannot be imported"),
        ("tests.gate_hooks:COMMITS", "is not callable"),
        ("tests.gate_hooks:bad_return", "must return a bool"),
    ],
)
def test_a_broken_callable_is_a_config_error(call: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        _check(GateCheck(id="c", call=call))


# -- config.load -----------------------------------------------------------------------


def _config(
    gate_settings: GateSettings | None, pattern: str = "execute_verify"
) -> RuntimeConfig:
    tools = {
        "r": ToolEntry(id="r", kind="python", target="m:f", effects="read"),
        "w": ToolEntry(id="w", kind="python", target="m:f", effects="write"),
    }
    agents = {
        "reader": AgentDef(id="reader", instructions="x", model_profile="p/c", tools=["r"]),
        "typed": AgentDef(id="typed", instructions="x", model_profile="p/c", output_schema="s"),
        "writer": AgentDef(id="writer", instructions="x", model_profile="p/c", tools=["r", "w"]),
    }
    mode = ModeDef(id="v", pattern=pattern, gate=gate_settings)
    return RuntimeConfig(providers={}, tools=tools, agents=agents, modes={"v@1": mode})


def test_load_accepts_a_checker_with_read_tools_only() -> None:
    cfg = _config(GateSettings(checker="reader"))
    assert config.gate_errors(cfg.modes["v@1"], cfg) == []


@pytest.mark.parametrize(
    ("settings", "pattern", "message"),
    [
        (GateSettings(checker="writer"), "execute_verify", "'w' has effects 'write'"),
        (GateSettings(checker="nobody"), "execute_verify", "unknown agent 'nobody'"),
        (GateSettings(), "single", "used only by pattern 'execute_verify'"),
        (None, "execute_verify", "pattern 'execute_verify' needs a gate"),
        (GateSettings(checker="typed"), "execute_verify", "must not name an output_schema"),
        (
            GateSettings(checks=[NEEDS_V2, NEEDS_V2]),
            "execute_verify",
            "duplicate id 'v2'",
        ),
    ],
)
def test_load_refuses_a_bad_gate(
    settings: GateSettings | None, pattern: str, message: str
) -> None:
    cfg = _config(settings, pattern)
    (error,) = config.gate_errors(cfg.modes["v@1"], cfg)
    assert message in error
