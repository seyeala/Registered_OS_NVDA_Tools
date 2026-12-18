"""The ``plan_execute_review`` pattern: a planner plans, an executor drafts, a reviewer checks.

Roles come from the mode's ``roles``, each a mapping with an ``agent`` id:

- ``planner`` (required): writes a plan for the task.
- ``executor`` (optional): carries out the plan; defaults to the task's own agent.
- ``reviewer`` (required): judges the draft. Its optional ``rounds`` sets the default number
  of review rounds, and its optional ``max_rounds`` the most a ``review_rounds`` parameter
  may ask for.

Flow: plan, draft, review. While the reviewer asks for a revision and review rounds remain,
the executor revises the draft with the reviewer's feedback and the reviewer looks again.
``review_rounds`` (a run parameter, else ``roles.reviewer.rounds``, else 1) is the most
revisions the executor may make; so the reviewer runs at most ``review_rounds + 1`` times.
A value above ``roles.reviewer.max_rounds`` is a ConfigError, raised when the task is submitted
(the pattern's ``check``), so such a task is never accepted.
Without ``max_rounds`` only the task's usage limits bound the loop. The final draft is
returned whether or not it was approved.

Reviewer convention: the reply starts with ``APPROVE`` when the draft is acceptable, or with
``REVISE`` followed by the feedback when it is not. A reply that starts with neither counts as
a revision request, with the whole reply as feedback. A reviewer with an ``output_schema``
(ADR-0011 layer 4) may instead return a JSON object with a ``verdict`` (``APPROVE`` or
``REVISE``) and optional ``findings`` (a string or a list of strings), used as the feedback.

Agents run strictly one after another: a durable engine replays a workflow's steps in the
order they started, so concurrent runs in one task would break recovery.
"""

from __future__ import annotations

import json
from typing import Any

from agent_runtime.contracts import AgentFactory, ConfigError, ResolvedRun
from agent_runtime.patterns import register, run_agent

APPROVE = "APPROVE"
REVISE = "REVISE"
DEFAULT_REVIEW_ROUNDS = 1

# Leading characters ignored when reading the verdict (markdown emphasis, headings, quotes).
_DECORATION = " \t\r\n*_#>`"


def parse_verdict(reply: str) -> tuple[bool, str]:
    """Read a reviewer reply as ``(approved, feedback)``. See the module docstring."""
    structured = _structured_verdict(reply)
    if structured is not None:
        return structured
    text = reply.lstrip(_DECORATION)
    if text.upper().startswith(APPROVE):
        return True, ""
    if text.upper().startswith(REVISE):
        feedback = text[len(REVISE) :].lstrip(_DECORATION + ":-").strip()
        return False, feedback or reply.strip()
    return False, reply.strip()


def _structured_verdict(reply: str) -> tuple[bool, str] | None:
    """A structured reply (a JSON object with a string ``verdict``) as ``(approved, feedback)``;
    ``None`` for any other reply."""
    if not reply.lstrip().startswith("{"):
        return None
    try:
        data = json.loads(reply)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("verdict"), str):
        return None
    if data["verdict"].strip().upper() == APPROVE:
        return True, ""
    findings = data.get("findings")
    if isinstance(findings, list):
        feedback = "\n".join(f"- {item}" for item in findings)
    elif findings is None:
        feedback = ""
    else:
        feedback = str(findings)
    return False, feedback or reply.strip()


def _role(run: ResolvedRun, name: str) -> dict[str, Any]:
    return run.mode.roles.get(name, {})


def _role_agent(run: ResolvedRun, name: str, default: str | None = None) -> str:
    agent_id = _role(run, name).get("agent", default)
    if not agent_id:
        raise ConfigError(
            f"pattern 'plan_execute_review' needs roles.{name}.agent in mode {run.mode.id!r}"
        )
    return agent_id


def _whole_number(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ConfigError(f"{name} must be a whole number >= 0, got {value!r}")
    return value


def review_rounds(run: ResolvedRun) -> int:
    """``review_rounds`` param, else ``roles.reviewer.rounds``, else 1; at most
    ``roles.reviewer.max_rounds`` when the mode sets it."""
    reviewer = _role(run, "reviewer")
    value = run.params.get("review_rounds", reviewer.get("rounds"))
    rounds = DEFAULT_REVIEW_ROUNDS if value is None else _whole_number("review_rounds", value)
    if reviewer.get("max_rounds") is not None:
        most = _whole_number("roles.reviewer.max_rounds", reviewer["max_rounds"])
        if rounds > most:
            raise ConfigError(
                f"review_rounds {rounds} is more than mode '{run.mode.id}@{run.mode.version}' "
                "allows "
                f"(roles.reviewer.max_rounds: {most})"
            )
    return rounds


def _execute_prompt(task: str, plan: str) -> str:
    return f"Task:\n{task}\n\nPlan:\n{plan}\n\nCarry out the plan. Reply with the result only."


def _review_prompt(task: str, draft: str) -> str:
    return (
        f"Task:\n{task}\n\nDraft:\n{draft}\n\n"
        f"Reply {APPROVE} if the draft fully answers the task, "
        f"otherwise {REVISE} followed by what to change."
    )


def _revise_prompt(task: str, plan: str, draft: str, feedback: str) -> str:
    return (
        f"Task:\n{task}\n\nPlan:\n{plan}\n\nPrevious draft:\n{draft}\n\n"
        f"Reviewer feedback:\n{feedback}\n\n"
        "Revise the draft to address the feedback. Reply with the revised result only."
    )


def check(run: ResolvedRun) -> None:
    """Raise ConfigError unless the mode names a planner and a reviewer and ``review_rounds``
    is valid."""
    _role_agent(run, "planner")
    _role_agent(run, "reviewer")
    review_rounds(run)


@register("plan_execute_review", check=check)
async def plan_execute_review(run: ResolvedRun, agent_for: AgentFactory) -> str:
    planner = agent_for(_role_agent(run, "planner"))
    executor = agent_for(_role_agent(run, "executor", default=run.agent.id))
    reviewer = agent_for(_role_agent(run, "reviewer"))
    rounds = review_rounds(run)

    plan = await run_agent(planner, run.input)
    draft = await run_agent(executor, _execute_prompt(run.input, plan))
    approved, feedback = parse_verdict(await run_agent(reviewer, _review_prompt(run.input, draft)))
    revisions = 0
    while not approved and revisions < rounds:
        draft = await run_agent(executor, _revise_prompt(run.input, plan, draft, feedback))
        revisions += 1
        approved, feedback = parse_verdict(
            await run_agent(reviewer, _review_prompt(run.input, draft))
        )
    return draft
