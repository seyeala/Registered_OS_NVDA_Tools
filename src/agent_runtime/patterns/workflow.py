"""The ``workflow`` pattern: a fixed list of steps, run by code (ADR-0011 layers 1-2).

The mode lists ``steps`` (``StepDef``), run in order. Each step is one agent with one goal:

- **Fresh context.** The step's agent starts a new run whose prompt holds only the task input,
  the step's goal and the previous step's hand-off; no chat history passes between steps.
- **Hand-off.** A step's output is its hand-off to the next. Every step but the last has an
  agent with an ``output_schema`` (``config.load`` requires it), so the hand-off is a JSON
  object validated before the next step reads it. The last step's output is the task's.
- **Own budget.** A step with ``budgets`` runs under those limits, counted for that step alone
  (``patterns.separate_usage``); a step without runs under the task's limits (the mode's
  ``budgets``, or the default request limit), also counted for that step alone. The task's usage
  is the sum of its steps'.
- **Optional gate.** A step with a ``gate`` has its output verified as pattern
  ``execute_verify`` does (``execute_verify.verify``), with the mode's ``escalation`` setting;
  the step's agent revises on rejection, and the gate's commit runs once approved. Checks and the
  commit get the step id in their payload; an escalation's call id is
  ``escalation-<step>-<n>``.
- **Failure.** A step that fails stops the workflow. The task fails with ``StepFailed`` (or, on a
  spent budget, ``UsageLimitExceeded``), whose message names the step: ``step 2 of 3 'draft'
  (agent 'demo.writer') failed: ...``.

Durability comes from the engine: every model request, tool call and gate step is recorded, so a
worker that stops during step 2 resumes in step 2; step 1's records are replayed, not run again.
"""

from __future__ import annotations

from pydantic_ai.exceptions import RunCancelled, UsageLimitExceeded

from agent_runtime.contracts import AgentFactory, ConfigError, ResolvedRun, StepDef, agent_ref
from agent_runtime.patterns import limits_for, register, run_agent, separate_usage
from agent_runtime.patterns.execute_verify import check_callables, verify

__all__ = ["StepFailed", "check", "workflow"]

# Errors of the durable engine itself (cancellation, recovery) pass through unchanged, except
# those that report a failed step or activity: they are the step's failure and name no step.
_ENGINE_MODULES = ("dbos", "temporalio")
_ENGINE_FAILURES = ("ActivityError", "ChildWorkflowError", "DBOSMaxStepRetriesExceeded")


class StepFailed(Exception):
    """A workflow step failed; the message names the step and the cause."""


def check(run: ResolvedRun) -> None:
    """Raise ConfigError unless the mode has steps whose gates' callables import."""
    if not run.mode.steps:
        raise ConfigError(f"pattern 'workflow' needs steps in mode {run.mode.id!r}")
    for step in run.mode.steps:
        if step.gate is not None:
            check_callables(step.gate)


def _prompt(task: str, index: int, steps: list[StepDef], handoff: str | None) -> str:
    step = steps[index]
    parts = [f"Task:\n{task}", f"You are step {index + 1} of {len(steps)}: {step.id!r}."]
    if step.goal:
        parts.append(f"Your goal in this step:\n{step.goal}")
    if handoff is not None:
        parts.append(f"Hand-off from step {steps[index - 1].id!r} (validated):\n{handoff}")
    return "\n\n".join(parts)


@register("workflow", check=check)
async def workflow(run: ResolvedRun, agent_for: AgentFactory) -> str:
    steps = run.mode.steps
    handoff: str | None = None
    for index, step in enumerate(steps):
        where = f"step {index + 1} of {len(steps)} {step.id!r} (agent {step.agent!r})"
        try:
            with separate_usage(limits_for(step.id)):
                agent = agent_for(agent_ref(step.agent, step.model_profile))
                prompt = _prompt(run.input, index, steps, handoff)
                output = await run_agent(agent, prompt)
                if step.gate is not None:
                    output = await verify(
                        step.gate, agent, agent_for, prompt, output, run.mode.escalation, step.id
                    )
        except UsageLimitExceeded as exc:
            raise UsageLimitExceeded(f"{where}: {exc.message}") from None
        except RunCancelled:  # RunTimedOut included: the engines map it to timed_out
            raise
        except Exception as exc:
            kind = type(exc)
            engine_error = kind.__module__.split(".")[0] in _ENGINE_MODULES
            if engine_error and kind.__name__ not in _ENGINE_FAILURES:
                raise
            raise StepFailed(f"{where} failed: {type(exc).__name__}: {exc}") from None
        handoff = output
    assert handoff is not None  # config.load and check() require at least one step
    return handoff
