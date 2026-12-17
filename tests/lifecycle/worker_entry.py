"""Worker process for lifecycle tests: registers the ``counting`` and ``scripted`` model
adapters, then serves.

Run from the repository root: python -m tests.lifecycle.worker_entry
"""

from __future__ import annotations

from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import models, worker
from tests import scripted_models  # noqa: F401  (registers the "scripted" adapter)

CALLS = 3


def counting(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Call append_count three times, one call per model turn, then answer."""
    done = sum(
        isinstance(part, ToolReturnPart) for msg in messages for part in msg.parts
    )
    if done < CALLS:
        return ModelResponse(parts=[ToolCallPart("append_count", {"n": done + 1})])
    return ModelResponse(parts=[TextPart(f"counted {done}")])


@models.register("counting")
def _counting(provider, entry):
    return FunctionModel(counting)


if __name__ == "__main__":
    worker.main()
