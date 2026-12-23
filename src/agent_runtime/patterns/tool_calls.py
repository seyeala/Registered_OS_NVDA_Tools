"""The tool calls behind an agent's output, read from its messages: as data for the coverage
check of ``plan_cover_verify``, and as text for a reviewer's prompt."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic_ai.messages import ToolCallPart, ToolReturnPart

__all__ = ["MAX_EVIDENCE_CHARS", "MAX_RESULT_CHARS", "Call", "evidence", "tool_calls", "was_cut"]

# Characters of tool evidence a prompt holds: per result, and over all calls.
MAX_RESULT_CHARS = 2000
MAX_EVIDENCE_CHARS = 40000


@dataclass
class Call:
    """One tool call. ``outcome`` is ``None`` while it has no result, else Pydantic AI's
    outcome: ``success``, ``failed``, ``denied``, ``retried`` and so on."""

    tool: str
    args: dict[str, Any]
    args_text: str
    turn: int  # the message it was made in: calls of one turn go out together
    outcome: str | None = None
    content: Any = None
    text: str = ""


def tool_calls(messages: Sequence[Any]) -> list[Call]:
    """Every tool call in ``messages`` with its result, oldest first."""
    calls: list[Call] = []
    waiting: dict[str, Call] = {}  # calls without a result yet; ids may repeat between runs
    for turn, message in enumerate(messages):
        for part in message.parts:
            if isinstance(part, ToolCallPart):
                text = part.args_as_json_str()
                try:
                    args = part.args_as_dict()
                except (ValueError, AssertionError):  # not a JSON object: the call failed
                    args = {}
                call = Call(part.tool_name, args, text, turn)
                waiting[part.tool_call_id] = call
                calls.append(call)
            elif isinstance(part, ToolReturnPart) and part.tool_call_id in waiting:
                call = waiting.pop(part.tool_call_id)
                call.outcome = part.outcome
                call.content = part.content
                call.text = part.model_response_str()
    return calls


def evidence(calls: Sequence[Call]) -> str:
    """The calls with their results, one per line. Long results are cut to
    ``MAX_RESULT_CHARS`` and only the latest ``MAX_EVIDENCE_CHARS`` of calls are kept."""
    lines: list[str] = []
    for call in calls:
        result = call.text
        if len(result) > MAX_RESULT_CHARS:
            cut = len(result) - MAX_RESULT_CHARS
            result = f"{result[:MAX_RESULT_CHARS]}...[{cut} characters cut]"
        lines.append(f"- {call.tool}({call.args_text}) -> {result}")
    kept, size = len(lines), 0
    while kept and size + len(lines[kept - 1]) <= MAX_EVIDENCE_CHARS:
        kept -= 1
        size += len(lines[kept])
    if kept:
        lines[:kept] = [f"[{kept} earlier calls cut]"]
    return "\n".join(lines)


def was_cut(calls: Sequence[Call]) -> bool:
    """Whether ``evidence`` leaves out a part of ``calls``."""
    full = sum(len(f"- {c.tool}({c.args_text}) -> {c.text}") for c in calls)
    return full > MAX_EVIDENCE_CHARS or any(len(c.text) > MAX_RESULT_CHARS for c in calls)
