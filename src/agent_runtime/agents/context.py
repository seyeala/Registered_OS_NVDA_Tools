"""Context management for agent runs (ADR-0011 layer 6, WP19).

Every agent is built with two hooks that read the task's ``ContextSettings`` (the mode's
``context``), which ``use`` sets for the task in progress; outside ``use`` they do nothing.

- **Observation masking** (``mask_after: k``): before each model request, the content of every
  successful tool result older than the last ``k`` model responses is replaced with a one-line
  placeholder naming the tool, its arguments and the size of the result. The model's own
  turns, tool calls included, are kept, so the record of what was done stays whole while old
  observations stop being re-sent; the one exception is the text of an old ``update_notes``
  call that a later call replaced. The placeholder keeps the tool call id, so call and result
  still pair up for the provider. Denials, failures and retry requests are kept as they are.
  Large *arguments* of other tools are not masked: a tool that takes large text keeps
  costing its size on every request.
- **Notes** (``notes: true``): the agent gets an ``update_notes`` tool that replaces its notes;
  the current notes are added to the instructions of each request. Instructions come before
  the history, so each update makes the provider's prompt cache miss once. The notes live in
  the run's own history (the arguments of the latest ``update_notes`` call), so no file is
  read or written in workflow code.

Both are pure functions of the message history, so a recovered run that replays recorded
model responses sends the same requests as the run it replaces. Agents are built once, before
the engine launches; the settings reach them per task through a context variable, as the
shared usage does (``patterns.task_usage``).
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from pydantic_ai import RunContext
from pydantic_ai.capabilities import ProcessHistory
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.tools import Tool, ToolDefinition
from pydantic_ai.toolsets import FunctionToolset

from agent_runtime.contracts import ContextSettings

__all__ = [
    "MASK_PREFIX",
    "NOTES_TOOL",
    "current",
    "mask",
    "notes_instruction",
    "notes_text",
    "notes_toolset",
    "process_history",
    "use",
]

NOTES_TOOL = "update_notes"
MASK_PREFIX = "[masked]"
_ARGS_CHARS = 200  # longest argument text a placeholder repeats

_settings: ContextVar[ContextSettings | None] = ContextVar(
    "agent_runtime_context_settings", default=None
)


@contextmanager
def use(settings: ContextSettings) -> Iterator[None]:
    """Apply ``settings`` to every agent run inside the block."""
    token = _settings.set(settings)
    try:
        yield
    finally:
        _settings.reset(token)


def current() -> ContextSettings | None:
    return _settings.get()


# -- masking ------------------------------------------------------------------------------------


def mask(messages: list[ModelMessage], keep_turns: int) -> list[ModelMessage]:
    """``messages`` with tool results older than the last ``keep_turns`` model responses
    replaced by placeholders. Results already masked are left as they are."""
    responses = [i for i, m in enumerate(messages) if isinstance(m, ModelResponse)]
    if len(responses) <= keep_turns:
        return messages
    cutoff = responses[-keep_turns]  # results before the k-th newest response are old
    calls = {
        part.tool_call_id: part
        for m in messages
        if isinstance(m, ModelResponse)
        for part in m.parts
        if isinstance(part, ToolCallPart)
    }
    latest_notes = _latest_notes_call(messages)
    out: list[ModelMessage] = []
    for i, message in enumerate(messages):
        if i < cutoff and isinstance(message, ModelRequest):
            parts = [
                _placeholder(part, calls.get(part.tool_call_id)) if _maskable(part) else part
                for part in message.parts
            ]
            message = dataclasses.replace(message, parts=parts)
        elif i < cutoff and isinstance(message, ModelResponse):
            parts = [
                _superseded(part) if _old_notes(part, latest_notes) else part
                for part in message.parts
            ]
            message = dataclasses.replace(message, parts=parts)
        out.append(message)
    return out


def _maskable(part: Any) -> bool:
    """A plain, successful tool result not masked yet. Denials, failures and retry requests
    keep their text, so the model still knows why a call did not work; typed results (tool
    search, capability loading, computer use) carry state pydantic_ai reads back."""
    return (
        type(part) is ToolReturnPart
        and part.outcome == "success"
        and not (isinstance(part.content, str) and part.content.startswith(MASK_PREFIX))
    )


def _latest_notes_call(messages: list[ModelMessage]) -> ToolCallPart | None:
    for message in reversed(messages):
        if isinstance(message, ModelResponse):
            for part in reversed(message.parts):
                if isinstance(part, ToolCallPart) and part.tool_name == NOTES_TOOL:
                    return part
    return None


def _old_notes(part: Any, latest: ToolCallPart | None) -> bool:
    """An ``update_notes`` call that a later one replaced: its text is no longer the notes."""
    return (
        isinstance(part, ToolCallPart)
        and part.tool_name == NOTES_TOOL
        and part is not latest
        and part.args != _SUPERSEDED
    )


_SUPERSEDED = {"text": f"{MASK_PREFIX} replaced by a later {NOTES_TOOL} call"}


def _superseded(part: ToolCallPart) -> ToolCallPart:
    return dataclasses.replace(part, args=dict(_SUPERSEDED))


def _placeholder(part: ToolReturnPart, call: ToolCallPart | None) -> ToolReturnPart:
    args = _text(call.args) if call is not None and call.args else ""
    if len(args) > _ARGS_CHARS:
        args = args[:_ARGS_CHARS] + "..."
    note = (
        f"{MASK_PREFIX} {part.tool_name}({args}) returned {len(_text(part.content))} "
        "characters; the result is no longer shown. Call the tool again if you need it."
    )
    return dataclasses.replace(part, content=note)


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=repr, ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(value)


async def _process(messages: list[ModelMessage]) -> list[ModelMessage]:
    settings = _settings.get()
    if settings is None or settings.mask_after is None:
        return messages
    return mask(messages, settings.mask_after)


def process_history() -> ProcessHistory[Any]:
    """The capability every agent is built with: masks old tool results when the task's mode
    asks for it."""
    return ProcessHistory(_process)


# -- notes --------------------------------------------------------------------------------------


def update_notes(text: str) -> str:
    """Replace your notes with ``text``. Your notes are shown to you at every turn, even after
    old tool results are hidden: keep in them what you have found and what is left to do.

    Args:
        text: The complete new notes; they replace the previous notes.
    """
    return f"notes saved ({len(text)} characters)"


async def _notes_enabled(ctx: RunContext[Any], tool_def: ToolDefinition) -> ToolDefinition | None:
    settings = _settings.get()
    return tool_def if settings is not None and settings.notes else None


def notes_toolset() -> FunctionToolset[Any]:
    """The ``update_notes`` tool, offered only when the task's mode sets ``notes: true``."""
    return FunctionToolset([Tool(update_notes, prepare=_notes_enabled)], id="agent_runtime.notes")


def notes_text(messages: list[ModelMessage]) -> str | None:
    """The notes the run holds: the text of its latest ``update_notes`` call."""
    for message in reversed(messages):
        if isinstance(message, ModelResponse):
            for part in reversed(message.parts):
                if isinstance(part, ToolCallPart) and part.tool_name == NOTES_TOOL:
                    try:
                        text = part.args_as_dict().get("text")
                    except ValueError:  # arguments the model sent as invalid JSON
                        continue
                    if isinstance(text, str):
                        return text
    return None


def notes_instruction(ctx: RunContext[Any]) -> str | None:
    """An instruction holding the current notes, when the task's mode sets ``notes: true``."""
    settings = _settings.get()
    if settings is None or not settings.notes:
        return None
    notes = notes_text(ctx.messages)
    if notes is None:
        return f"You have no notes yet. Use {NOTES_TOOL} to keep notes."
    return f"Your notes (latest {NOTES_TOOL}):\n{notes}"
