"""Scripted FunctionModels for pattern tests, and the ``scripted`` model adapter.

- ``planner`` replies with a fixed plan.
- ``writer`` replies ``draft v1``, or ``draft v<N+1>`` when asked to revise ``draft v<N>``.
- ``picky`` asks for a revision until it sees ``draft v3``, then approves.
- ``approver`` approves anything.
- ``notary`` calls ``save_note`` once (tool call id ``note-1``), then reports what the tool
  returned: ``save_note said: <content>``, which shows whether the call ran or was denied.
- ``looper`` calls ``append_count`` once per turn and never answers, so only a usage limit or
  a time limit stops it.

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


def looper(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    CALLS.append("looper")
    n = len(_tool_returns(messages)) + 1
    return ModelResponse(parts=[ToolCallPart("append_count", {"n": n}, f"count-{n}")])


SCRIPTS: dict[str, Script] = {
    "planner": planner,
    "writer": writer,
    "picky": picky,
    "approver": approver,
    "notary": notary,
    "looper": looper,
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
        agent("test.approver", "approver"),
    ]
    return RuntimeConfig(
        providers={provider.id: provider},
        tools={},
        agents={a.id: a for a in agents},
        modes=dict(base.modes),
    )
