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
- ``ESCALATE``, or a revision still not approved after ``gate.max_retries`` retries: the gate
  escalates (ADR-0011 layer 7). With the mode's ``escalation: off`` (the default) the task fails
  with ``GateFailed``, whose message holds the findings and the check reports. With
  ``escalation: ask`` the task waits (state ``waiting``) on one pending call, tool name
  ``gate.escalate``, id ``escalation-<n>``, whose args hold the question, the findings and the
  output. ``api.approve`` decides it: denied, the task fails; approved without an answer, the
  output is accepted (the commit runs, even if checks failed: the person overrides them);
  approved with an answer, the executor revises the output with it and the gate starts over,
  with its retries counted from zero. The wait is durable: a reply given while no worker runs
  is acted on once a worker recovers the task. With no reply within the approval timeout the
  task fails.

Checks and the commit run through ``patterns.gate_step``, so a recovered task replays their
recorded results. Agents run one after another.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from agent_runtime.contracts import AgentFactory, ConfigError, GateSettings, ResolvedRun
from agent_runtime.patterns import escalate, gate_step, register, run_agent, run_agent_output
from agent_runtime.patterns import gate as gate_io

__all__ = [
    "ESCALATION_CALL",
    "ESCALATION_TOOL",
    "MAX_FAILURE_CHARS",
    "GateFailed",
    "GateVerdict",
    "check",
    "check_callables",
    "execute_verify",
    "verify",
]

# Characters of findings and reports kept in a failed task's error message.
MAX_FAILURE_CHARS = 8000
# The pending call a task waiting on a person lists: tool name, and id prefix ("escalation-1").
ESCALATION_TOOL = "gate.escalate"
ESCALATION_CALL = "escalation"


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
    check_callables(settings)


def check_callables(settings: GateSettings) -> None:
    """Raise ConfigError unless every callable the gate names imports."""
    for call in [c.call for c in settings.checks if c.call] + [settings.commit]:
        if call is not None:
            gate_io.resolve(call)


def _revise_prompt(task: str, output: str, feedback: str) -> str:
    return (
        f"Task:\n{task}\n\nYour previous result:\n{output}\n\n"
        f"The verifier did not accept it:\n{feedback}\n\n"
        "Fix every point and reply with the complete revised result only."
    )


def _checker_prompt(
    task: str, output: str, checklist: list[str], reports: str, guidance: str = ""
) -> str:
    items = "\n".join(f"- {item}" for item in checklist) or "- The result fully answers the task."
    passed = f"\n\nAutomatic checks passed:\n{reports}" if reports else ""
    person = f"\n\n{guidance}" if guidance else ""
    return (
        f"Task:\n{task}\n\nResult to verify:\n{output}{passed}{person}\n\n"
        f"Checklist:\n{items}\n\n"
        "Use your tools to confirm each item. Reply with verdict APPROVE if every item holds, "
        "REVISE with findings the author must fix, or ESCALATE with findings if a person must "
        "decide."
    )


def _cap(text: str) -> str:
    if len(text) <= MAX_FAILURE_CHARS:
        return text
    return f"{text[:MAX_FAILURE_CHARS]}...[{len(text) - MAX_FAILURE_CHARS} more characters]"


async def _run_checks(
    gate: GateSettings, base: dict[str, Any], output: str
) -> tuple[bool, str]:
    """Run every check; return whether all passed and their reports."""
    passed_all = True
    reports: list[str] = []
    payload = {**base, "output": output}
    for gate_check in gate.checks:
        spec = {"check": gate_check.model_dump(), "cwd_env": gate.cwd_env}
        result = await gate_step("check", spec, payload)
        passed_all = passed_all and result["passed"]
        status = "passed" if result["passed"] else "FAILED"
        report = result["report"].strip()
        reports.append(f"[{gate_check.id}] {status}" + (f"\n{report}" if report else ""))
    return passed_all, "\n\n".join(reports)


async def _ask_person(question: str, output: str, findings: str, call_id: str) -> str | None:
    """Escalate to a person (mode ``escalation: ask``). Returns their answer, or ``None`` when
    they accept the output as it is; raises GateFailed when they deny it."""
    call = {
        "tool_call_id": call_id,
        "tool_name": ESCALATION_TOOL,
        "args": {"question": _cap(question), "findings": _cap(findings), "output": _cap(output)},
    }
    reply = await escalate({"question": question, "calls": [call]})
    answer = (reply.get("answer") or "").strip()
    if not reply.get("approvals", {}).get(call_id, False):
        reason = f": {answer}" if answer else ""
        raise GateFailed(_cap(f"a person declined the escalation{reason}\n{question}\n{findings}"))
    return answer or None


@register("execute_verify", check=check)
async def execute_verify(run: ResolvedRun, agent_for: AgentFactory) -> str:
    gate = _gate(run)
    executor = agent_for(_executor(run))
    output = await run_agent(executor, run.input)
    return await verify(gate, executor, agent_for, run.input, output, run.mode.escalation)


async def verify(
    gate: GateSettings,
    executor: Any,
    agent_for: AgentFactory,
    task: str,
    output: str,
    escalation: str,
    step: str | None = None,
) -> str:
    """Run the gate on ``output`` (the executor's answer to ``task``) until it is approved;
    return the approved output, after the commit. Raises GateFailed when it is not approved.

    ``step`` names the workflow step the gate belongs to (pattern ``workflow``): it is added to
    the payload of the checks and the commit, and to the escalation call id
    (``escalation-<step>-<n>``).
    """
    checker = agent_for(gate.checker) if gate.checker is not None else None
    base: dict[str, Any] = {"input": task}
    prefix = ESCALATION_CALL
    if step is not None:
        base["step"] = step
        prefix = f"{ESCALATION_CALL}-{step}"
    retries = 0
    escalations = 0
    guidance = ""  # the person's latest answer, with the findings it replied to
    while True:
        passed, reports = await _run_checks(gate, base, output)
        if not passed:
            verdict = GateVerdict(verdict="REVISE", findings=[f"Checks failed:\n{reports}"])
        elif checker is not None:
            verdict = await run_agent_output(
                checker,
                _checker_prompt(task, output, gate.checklist, reports, guidance),
                output_type=GateVerdict,
            )
        else:
            verdict = GateVerdict(verdict="APPROVE")

        approved = verdict.verdict == "APPROVE"
        feedback = ""
        if not approved:
            findings = "\n".join(f"- {item}" for item in verdict.findings)
            findings = findings or "- (no findings given)"
            if verdict.verdict == "ESCALATE":
                question = f"The checker escalated after {retries} retries."
            elif retries >= gate.max_retries:
                question = f"The gate did not approve after {retries} retries."
            else:
                retries += 1
                feedback = findings
            if not feedback:  # escalate
                if escalation == "off":
                    raise GateFailed(_cap(f"{question[0].lower()}{question[1:-1]}:\n{findings}"))
                escalations += 1
                answer = await _ask_person(
                    question, output, findings, f"{prefix}-{escalations}"
                )
                if answer is None:
                    approved = True  # the person accepts the output as it is
                else:
                    retries = 0  # the gate starts over on the person's answer
                    guidance = (
                        f"A person reviewed these findings:\n{findings}\n"
                        f"and answered:\n{answer}"
                    )
                    feedback = guidance

        if approved:
            if gate.commit is not None:
                await gate_step("commit", {"call": gate.commit}, {**base, "output": output})
            return output
        output = await run_agent(executor, _revise_prompt(task, output, feedback))
