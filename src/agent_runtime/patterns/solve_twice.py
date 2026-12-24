"""The ``solve_twice`` pattern: two independent solutions, and a third look where they differ
(ADR-0017).

One agent solves the task twice in separate conversations. Two careful but fallible tries seldom
make the same mistake, so:

- when both give the same short answer, that is the result;
- when they differ, or the answers are too long to compare, a third run gets both, with the parts
  each was made of. It goes back to the source for the parts that differ and works out the result.

So the extra work goes to the few places where a mistake is likely, whatever the task is about.
Nothing is planned and nobody judges an answer by its looks.

Roles: ``executor`` (optional) solves; it defaults to the task's own agent. ``settler`` (optional)
does the third run; it defaults to the executor and needs its tools to look things up.

A task is solved once, as in ``single``, when the executor has a tool that writes, or that runs
something outside the sandbox: a second run would do it again. The runs share the task's budget and
follow one another, because a durable engine replays steps in the order they started.
"""

from __future__ import annotations

from agent_runtime.contracts import AgentFactory, ResolvedRun
from agent_runtime.patterns import (
    gate_step,
    note_accepted,
    note_attempt,
    register,
    role_agent,
    run_agent,
)
from agent_runtime.patterns.plan_cover_verify import ballot

MAX_SOLUTION_CHARS = 40_000

SHOW = (
    "\n\nBefore the final answer, list every part it is made of, one line for each, with its value "
    "and where it comes from, so that another person can check each part. Then give the final "
    "answer in the form asked for above."
)


def settle_prompt(task: str, first: str, second: str) -> str:
    return (
        f"Task:\n{task}\n\nTwo workers solved this task without seeing each other's work.\n\n"
        f"First solution:\n{first[:MAX_SOLUTION_CHARS]}\n\n"
        f"Second solution:\n{second[:MAX_SOLUTION_CHARS]}\n\n"
        "Compare them part by part and find every part on which they differ, or that only one of "
        "them has. For each go back to the source itself, the task's text or a tool result of your "
        "own, and work out what is right. Either may be wrong, or both; how sure they sound says "
        "nothing. Parts on which they agree are most likely right. Then work out the final answer "
        "from the parts and give it in the form the task asks for."
    )


@register("solve_twice")
async def solve_twice(run: ResolvedRun, agent_for: AgentFactory) -> str:
    ref = role_agent(run, "executor", default=run.agent.id)
    executor = agent_for(ref)
    tools = (await gate_step("tools", {"agent": ref}, {}))["tools"]
    if not all(tool["repeatable"] for tool in tools):
        return await run_agent(executor, run.input, hand_in=True)
    given = []
    for attempt in (1, 2):
        note_attempt(attempt)
        given.append(await run_agent(executor, run.input + SHOW, hand_in=True))
    first, second = map(ballot, given)
    if first is not None and first == second:
        note_accepted(1, voted=True)
        return given[0]
    note_attempt(3)
    settler = agent_for(role_agent(run, "settler", default=ref))
    return await run_agent(settler, settle_prompt(run.input, *given), role="settler", hand_in=True)
