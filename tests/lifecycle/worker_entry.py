"""Worker process for lifecycle tests: registers the ``counting``, ``gated`` and ``scripted``
model adapters, then serves.

With ``$ASK_LOG`` set, every call of the engine's approval handler appends a line to that file,
so a test can count how often a task asked for a decision. The engine is ``$ENGINE`` (default
DBOS), as in the worker itself.

Run from the repository root: python -m tests.lifecycle.worker_entry
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import models, worker
from tests import scripted_models  # (also registers the "scripted" adapter)

CALLS = 3


def counting(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Call append_count three times, one call per model turn, then answer: as text, or with
    ``{"counted": n}`` when the agent has an output schema (a workflow step's hand-off)."""
    returns = [part for msg in messages for part in msg.parts if isinstance(part, ToolReturnPart)]
    done = len(returns)
    if os.environ.get("MODEL_LOG"):
        # One line per request the model actually receives: the worker's pid and how many
        # tool results in it are masked (WP19). A replayed response is not requested again.
        masked = sum(str(part.content).startswith("[masked]") for part in returns)
        with open(os.environ["MODEL_LOG"], "a") as log:
            log.write(f"{os.getpid()} {masked}\n")
    if done < CALLS:
        return ModelResponse(parts=[ToolCallPart("append_count", {"n": done + 1})])
    if info.output_tools:
        output = ToolCallPart(info.output_tools[0].name, {"counted": done})
        return ModelResponse(parts=[output])
    return ModelResponse(parts=[TextPart(f"counted {done}")])


@models.register("counting")
def _counting(provider, entry):
    return FunctionModel(counting)


def lookups(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Mode ultra's planner: two calls of append_count."""
    plan = [{"tool": "append_count", "purpose": f"count {n}"} for n in (1, 2)]
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"lookups": plan})])


def forgetful(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Make one planned call per run, so the second is made when the first run is sent back."""
    n = 2 if "work is missing" in scripted_models.last_prompt(messages) else 1
    if len(messages) == 1:
        return ModelResponse(parts=[ToolCallPart("append_count", {"n": n})])
    return ModelResponse(parts=[TextPart(f"counted {n}")])


@models.register("ultra")
def _ultra(provider, entry):
    return FunctionModel({"lookups": lookups, "forgetful": forgetful}[entry.id])


def gated(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Call append_count once (it needs approval), then report what it returned."""
    returns = [part for msg in messages for part in msg.parts if isinstance(part, ToolReturnPart)]
    if not returns:
        return ModelResponse(parts=[ToolCallPart("append_count", {"n": 1}, "count-1")])
    return ModelResponse(parts=[TextPart(f"tool said: {returns[0].content}")])


@models.register("gated")
def _gated(provider, entry):
    return FunctionModel(gated)


engine_module = importlib.import_module(
    f"agent_runtime.engine.{os.environ.get('ENGINE') or 'dbos'}_engine"
)
_ask = engine_module.ask_for_approval


async def _logged_ask(ctx, requests, token):
    if log := os.environ.get("ASK_LOG"):
        with Path(log).open("a") as f:
            f.write(f"{[call.tool_call_id for call in requests.approvals]}\n")
    return await _ask(ctx, requests, token)


# Looked up when the engine builds the agents, so the worker below uses it.
engine_module.ask_for_approval = _logged_ask


if __name__ == "__main__":
    worker.main()
