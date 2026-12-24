"""Scripted FunctionModels for pattern tests, and the ``scripted`` model adapter.

- ``planner`` replies with a fixed plan.
- ``writer`` replies ``draft v1``, or ``draft v<N+1>`` when asked to revise ``draft v<N>``.
- ``picky`` asks for a revision until it sees ``draft v3``, then approves.
- ``approver`` approves anything.
- ``notary`` calls ``save_note`` once (tool call id ``note-1``), then reports what the tool
  returned: ``save_note said: <content>``, which shows whether the call ran or was denied.
- ``notary2`` calls ``save_note`` twice in turn (``note-1``, then ``note-2`` with ``NOTE_2``),
  so the run waits twice; then it reports both tool returns, joined by `` | ``.
- ``clerk`` calls ``save_note`` (``note-1``), then ``append_count`` (``count-1``), then reports
  both tool returns, joined by `` | ``.
- ``looper`` calls ``append_count`` once per turn and never answers, so only a usage limit or
  a time limit stops it.
- ``reporter`` returns a structured output (for an agent whose schema is ``REPORT_SCHEMA``):
  a valid report when its prompt contains ``valid``, otherwise ``{"verdict": "MAYBE"}`` (not in
  the enum, and ``findings`` missing) every time it is asked.
- ``fixer`` (a gate's executor) replies ``result v1``, or ``result v<N+1>`` when asked to revise
  ``result v<N>``.
- ``verifier``, ``strict`` and ``escalator`` are gate checkers (typed verdict, WP22): they
  answer ``APPROVE``; ``REVISE`` with finding ``FINDING``; ``ESCALATE`` with ``FINDING``.
  ``deferrer`` escalates ``result v1`` and approves any later version (WP23).
- ``stepper`` is a workflow step (WP24): it records its prompt in ``PROMPTS``. With an output
  schema (``STEP_SCHEMA``) it hands off ``{"step": k}``, ``k`` one more than the hand-off it
  was given (1 when none); without one it answers ``done after <k - 1>``. ``misfit`` always
  hands off an object ``STEP_SCHEMA`` rejects.

Every call is appended to ``CALLS`` as the script's name, so tests can count role calls.
The adapter builds the script named by the model entry's ``id``.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import models
from agent_runtime.contracts import AgentDef, ModelEntry, ProviderProfile, RuntimeConfig

Script = Callable[[list[ModelMessage], AgentInfo], ModelResponse]

CALLS: list[str] = []


def last_prompt(messages: list[ModelMessage]) -> str:
    for message in reversed(messages):
        for part in message.parts:
            if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                return part.content
    return ""


def _reply(name: str, text: str) -> ModelResponse:
    CALLS.append(name)
    return ModelResponse(parts=[TextPart(text)])


def planner(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    return _reply("planner", "1. Write the answer.")


def writer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    previous = re.search(r"Previous draft:\ndraft v(\d+)", last_prompt(messages))
    version = int(previous.group(1)) + 1 if previous else 1
    return _reply("writer", f"draft v{version}")


def picky(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    if "draft v3" in last_prompt(messages):
        return _reply("picky", "APPROVE")
    return _reply("picky", "REVISE: add more detail.")


def approver(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    return _reply("approver", "**APPROVE**")


NOTE = "remember the milk"


def _tool_returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]


def notary(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    CALLS.append("notary")
    returns = _tool_returns(messages)
    if not returns:
        return ModelResponse(parts=[ToolCallPart("save_note", {"text": NOTE}, "note-1")])
    return ModelResponse(parts=[TextPart(f"save_note said: {returns[-1].content}")])


NOTE_2 = "buy bread"


def _report(returns: list[ToolReturnPart]) -> ModelResponse:
    return ModelResponse(parts=[TextPart(" | ".join(str(r.content) for r in returns))])


def notary2(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    CALLS.append("notary2")
    returns = _tool_returns(messages)
    if not returns:
        return ModelResponse(parts=[ToolCallPart("save_note", {"text": NOTE}, "note-1")])
    if len(returns) == 1:
        return ModelResponse(parts=[ToolCallPart("save_note", {"text": NOTE_2}, "note-2")])
    return _report(returns)


def clerk(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    CALLS.append("clerk")
    returns = _tool_returns(messages)
    if not returns:
        return ModelResponse(parts=[ToolCallPart("save_note", {"text": NOTE}, "note-1")])
    if len(returns) == 1:
        return ModelResponse(parts=[ToolCallPart("append_count", {"n": 1}, "count-1")])
    return _report(returns)


def looper(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    CALLS.append("looper")
    n = len(_tool_returns(messages)) + 1
    return ModelResponse(parts=[ToolCallPart("append_count", {"n": n}, f"count-{n}")])


REPORT_SCHEMA = {
    "title": "report",
    "type": "object",
    "properties": {
        "verdict": {"enum": ["APPROVE", "REVISE"]},
        "findings": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "findings"],
    "additionalProperties": False,
}


def reporter(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    CALLS.append("reporter")
    tool = info.output_tools[0].name
    prompt = next(
        (p.content for m in messages for p in m.parts
         if isinstance(p, UserPromptPart) and isinstance(p.content, str)),
        "",
    )
    if "valid" in prompt:
        report = {"verdict": "APPROVE", "findings": ["é works"]}
    else:
        report = {"verdict": "MAYBE"}
    return ModelResponse(parts=[ToolCallPart(tool, report)])


def fixer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    previous = re.search(r"Your previous result:\nresult v(\d+)", last_prompt(messages))
    version = int(previous.group(1)) + 1 if previous else 1
    return _reply("fixer", f"result v{version}")


FINDING = "the result does not cite its source"


def _verdict(name: str, info: AgentInfo, verdict: str) -> ModelResponse:
    CALLS.append(name)
    findings = [] if verdict == "APPROVE" else [FINDING]
    args = {"verdict": verdict, "findings": findings}
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])


def verifier(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    return _verdict("verifier", info, "APPROVE")


def strict(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    return _verdict("strict", info, "REVISE")


STEP_SCHEMA = {
    "type": "object",
    "properties": {"step": {"type": "integer"}},
    "required": ["step"],
    "additionalProperties": False,
}
PROMPTS: list[str] = []


def stepper(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    prompt = last_prompt(messages)
    PROMPTS.append(prompt)
    previous = re.search(r'"step": ?(\d+)', prompt)
    k = int(previous.group(1)) + 1 if previous else 1
    if not info.output_tools:
        return _reply("stepper", f"done after {k - 1}")
    CALLS.append("stepper")
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"step": k})])


def misfit(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    CALLS.append("misfit")
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"stage": "one"})])


def escalator(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    return _verdict("escalator", info, "ESCALATE")


def deferrer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    first = "Result to verify:\nresult v1\n" in last_prompt(messages)
    return _verdict("deferrer", info, "ESCALATE" if first else "APPROVE")


SCRIPTS: dict[str, Script] = {
    "planner": planner,
    "writer": writer,
    "picky": picky,
    "approver": approver,
    "notary": notary,
    "notary2": notary2,
    "clerk": clerk,
    "looper": looper,
    "reporter": reporter,
    "fixer": fixer,
    "verifier": verifier,
    "strict": strict,
    "escalator": escalator,
    "deferrer": deferrer,
    "stepper": stepper,
    "misfit": misfit,
}


@models.register("scripted")
def _scripted(provider: ProviderProfile, entry: ModelEntry) -> FunctionModel:
    return FunctionModel(SCRIPTS[entry.id or ""])


def scripted_config(base: RuntimeConfig) -> RuntimeConfig:
    """``base``'s modes with scripted agents under the ids the sample modes name.

    ``demo.assistant`` writes, ``demo.planner`` plans, ``demo.reviewer`` is picky and
    ``test.approver`` approves. No tools, so no subprocesses.
    """
    provider = ProviderProfile(
        id="scripted",
        adapter="scripted",
        access_class="local",
        models=[ModelEntry(id=name, capabilities=[name]) for name in SCRIPTS],
    )

    def agent(agent_id: str, script: str) -> AgentDef:
        return AgentDef(
            id=agent_id, instructions="Follow the script.", model_profile=f"scripted/{script}"
        )

    agents = [
        agent("demo.assistant", "writer"),
        agent("demo.planner", "planner"),
        agent("demo.reviewer", "picky"),
        agent("demo.reader", "approver"),  # of mode ultra's data check, off by default
        agent("test.approver", "approver"),
    ]
    return RuntimeConfig(
        providers={provider.id: provider},
        tools={},
        agents={a.id: a for a in agents},
        modes=dict(base.modes),
    )
