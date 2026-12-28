"""Read tool arguments that a model sent as JSON text where an object or a list belongs.

Models do this most with long arguments: one bracket too many makes the whole value text. The
schema's answer, "Input should be an object", then says nothing about the bracket, and the model
looks for a limit that does not exist. Here the text is read, or the answer says where it breaks.

They also write "None" for an argument they mean to leave out, and repeat it when it is refused.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

NOTHING = ("None", "none", "null")
AROUND = 60  # characters shown before and after the place where the text breaks


class ReadJsonText(AbstractCapability[Any]):
    """Before a tool's arguments are validated, replace JSON text by its value where the tool's
    schema wants an object or a list and allows no text, and the word None by no value where
    the argument may be left out."""

    async def before_tool_validate(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: str | dict[str, Any],
    ) -> str | dict[str, Any]:
        values: Any = args
        if isinstance(args, str):
            try:
                values = json.loads(args)
            except ValueError:
                return args  # the validation says where
        if not isinstance(values, dict):
            return args
        schema = tool_def.parameters_json_schema
        parts = schema.get("properties", {})
        read = {
            name: _value(name, value)
            for name, value in values.items()
            if isinstance(value, str)
            and value.lstrip()[:1] in ("{", "[")
            and _wants_structure(parts.get(name), schema)
        }
        read |= {
            name: None
            for name, value in values.items()
            if value in NOTHING
            and name not in schema.get("required", [])
            and "null" in _kinds(parts.get(name), schema, 0)
            and not _names(parts.get(name), value)
        }
        return {**values, **read} if read else args


def _wants_structure(part: Any, schema: dict[str, Any]) -> bool:
    kinds = _kinds(part, schema, 0)
    return bool(kinds & {"object", "array"}) and not kinds & {"string", "any"}


def _names(part: Any, word: str) -> bool:
    """Whether ``word`` is one of the fixed choices ``part`` lists, so that it means itself."""
    options = [part, *(part.get("anyOf") or part.get("oneOf") or [])]
    return any(word in o.get("enum", []) or word == o.get("const") for o in options)


def _kinds(part: Any, schema: dict[str, Any], depth: int) -> set[str]:
    """The JSON types ``part`` of ``schema`` allows; ``any`` when it does not say."""
    if not isinstance(part, dict) or depth > 8:
        return {"any"}
    ref = part.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        target: Any = schema
        for key in ref[2:].split("/"):
            target = target.get(key) if isinstance(target, dict) else None
        return _kinds(target, schema, depth + 1)
    if "type" in part:
        return {part["type"]} if isinstance(part["type"], str) else set(part["type"])
    options = part.get("anyOf") or part.get("oneOf") or part.get("allOf")
    if not options:
        return {"any"}
    return set().union(*(_kinds(option, schema, depth + 1) for option in options))


def _value(name: str, text: str) -> Any:
    """The value of ``text``. Closing brackets left over behind a complete value change nothing
    in it and are dropped; anything else that is wrong is for the model to correct."""
    start = len(text) - len(text.lstrip())
    try:
        value, end = json.JSONDecoder().raw_decode(text, start)
        if not text[end:].strip("]} \t\r\n"):
            return value
        problem = "there is more text after the end of the value"
    except json.JSONDecodeError as exc:
        problem, end = exc.msg, exc.pos
    before, after = text[max(0, end - AROUND) : end], text[end : end + AROUND]
    raise ModelRetry(
        f"{name} came as text that is not valid JSON: {problem}, at character {end} of "
        f"{len(text)}, between {before!r} and {after!r}. Its length is not the problem. Correct "
        "that place and send the value again."
    )
