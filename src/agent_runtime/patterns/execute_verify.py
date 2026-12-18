"""The ``execute_verify`` pattern: an executor works, a verifier gate decides (ADR-0011 layer 5).

The mode's ``gate`` (``GateSettings``) configures the gate; the executor is
``roles.executor.agent``, else the task's own agent.

Flow: the executor answers the task. The gate then runs every ``gate.checks`` entry (a command
or a callable; see ``patterns.gate``). If all pass and ``gate.checker`` names an agent, the
checker reviews the output against ``gate.checklist`` with its own tools (read tools only, as
``config.load`` requires) and returns a typed verdict: ``APPROVE``, ``REVISE`` or ``ESCALATE``,
with findings. No checks and no checker: the output is approved.

- ``APPROVE``: ``gate.commit``, if set, runs once as a recorded step, and the task ends with the
  executor's output. The commit runs only here: never before an approval, and never as one of
  the executor's tools.
- A failed check or ``REVISE``: the executor revises its output with the reports or findings,
  and the gate runs again, at most ``gate.max_retries`` times.
- ``ESCALATE``, or a revision still not approved after ``gate.max_retries`` retries: the task
  fails with ``GateFailed``, whose message holds the findings and the check reports. Escalation
  to a person is off; WP23 adds it as a mode setting.

Checks and the commit run through ``patterns.gate_step``, so a recovered task replays their
recorded results. Agents run one after another.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from agent_runtime.contracts import AgentFactory, ConfigError, GateSettings, ResolvedRun
from agent_runtime.patterns import gate as gate_io
from agent_runtime.patterns import gate_step, register, run_agent, run_agent_output

__all__ = ["MAX_FAILURE_CHARS", "GateFailed", "GateVerdict", "check", "execute_verify"]

# Characters of findings and reports kept in a failed task's error message.
MAX_FAILURE_CHARS = 8000


class GateVerdict(BaseModel):
    """The checker's typed reply."""

    verdict: Literal["APPROVE", "REVISE", "ESCALATE"]
    findings: list[str] = []


class GateFailed(Exception):
    """The gate did not approve: the checker escalated, or the retries ran out."""


def _gate(run: ResolvedRun) -> GateSettings:
    if run.mode.gate is None:
        raise ConfigError(f"pattern 'execute_verify' needs a gate in mode {run.mode.id!r}")
    return run.mode.gate


def _executor(run: ResolvedRun) -> str:
    agent_id = run.mode.roles.get("executor", {}).get("agent", run.agent.id)
    if not isinstance(agent_id, str) or not agent_id:
        raise ConfigError(f"mode {run.mode.id!r} roles.executor.agent must be an agent id")
    return agent_id


def check(run: ResolvedRun) -> None:
    """Raise ConfigError unless the mode has a gate whose callables import, and a valid
    executor; so a typo in ``gate.commit`` is refused at submission, not after approval."""
    settings = _gate(run)
    _executor(run)
    for call in [c.call for c in settings.checks if c.call] + [settings.commit]:
        if call is not None:
            gate_io.resolve(call)


def _revise_prompt(task: str, output: str, feedback: str) -> str:
    return (
        f"Task:\n{task}\n\nYour previous result:\n{output}\n\n"
        f"The verifier did not accept it:\n{feedback}\n\n"
        "Fix every point and reply with the complete revised result only."
    )


def _checker_prompt(task: str, output: str, checklist: list[str], reports: str) -> str:
    items = "\n".join(f"- {item}" for item in checklist) or "- The result fully answers the task."
    passed = f"\n\nAutomatic checks passed:\n{reports}" if reports else ""
    return (
        f"Task:\n{task}\n\nResult to verify:\n{output}{passed}\n\n"
        f"Checklist:\n{items}\n\n"
        "Use your tools to confirm each item. Reply with verdict APPROVE if every item holds, "
        "REVISE with findings the author must fix, or ESCALATE with findings if a person must "
        "decide."
    )


def _cap(text: str) -> str:
    if len(text) <= MAX_FAILURE_CHARS:
        return text
    return f"{text[:MAX_FAILURE_CHARS]}...[{len(text) - MAX_FAILURE_CHARS} more characters]"


async def _run_checks(gate: GateSettings, run: ResolvedRun, output: str) -> tuple[bool, str]:
    """Run every check; return whether all passed and their reports."""
    passed_all = True
    reports: list[str] = []
    payload = {"input": run.input, "output": output}
    for gate_check in gate.checks:
        spec = {"check": gate_check.model_dump(), "cwd_env": gate.cwd_env}
        result = await gate_step("check", spec, payload)
        passed_all = passed_all and result["passed"]
        status = "passed" if result["passed"] else "FAILED"
        report = result["report"].strip()
        reports.append(f"[{gate_check.id}] {status}" + (f"\n{report}" if report else ""))
    return passed_all, "\n\n".join(reports)


@register("execute_verify", check=check)
async def execute_verify(run: ResolvedRun, agent_for: AgentFactory) -> str:
    gate = _gate(run)
    executor = agent_for(_executor(run))
    checker = agent_for(gate.checker) if gate.checker is not None else None

    output = await run_agent(executor, run.input)
    retries = 0
    while True:
        passed, reports = await _run_checks(gate, run, output)
        if not passed:
            verdict = GateVerdict(verdict="REVISE", findings=[f"Checks failed:\n{reports}"])
        elif checker is not None:
            verdict = await run_agent_output(
                checker,
                _checker_prompt(run.input, output, gate.checklist, reports),
                output_type=GateVerdict,
            )
        else:
            verdict = GateVerdict(verdict="APPROVE")

        if verdict.verdict == "APPROVE":
            if gate.commit is not None:
                payload = {"input": run.input, "output": output}
                await gate_step("commit", {"call": gate.commit}, payload)
            return output

        findings = "\n".join(f"- {item}" for item in verdict.findings) or "- (no findings given)"
        if verdict.verdict == "ESCALATE":
            raise GateFailed(_cap(f"the checker escalated after {retries} retries:\n{findings}"))
        if retries >= gate.max_retries:
            raise GateFailed(
                _cap(f"the gate did not approve after {retries} retries:\n{findings}")
            )
        retries += 1
        output = await run_agent(executor, _revise_prompt(run.input, output, findings))
