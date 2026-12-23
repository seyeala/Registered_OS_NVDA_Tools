"""Turn recorded pairs into training sets (ADR-0014).

    uv run python scripts/export_pairs.py [--pairs DIR] [--answers FILE] [--unchecked] --out DIR

A pair is one task done by a mode such as ``ultra`` and by one plain run of the same agent
(``agent_runtime.patterns.pairs``). Two files are written, one JSON object per line, in the chat
format fine-tuning tools read (messages with ``tool_calls``, and ``tools``):

- ``sft.jsonl``: ``{"messages", "tools"}``. The mode's run, where its answer is right.
- ``preference.jsonl``: ``{"prompt", "chosen", "rejected", "tools"}``. The mode's run over the
  single run, where the mode's answer is right and the single run's is not.

Who is right:

- ``--answers FILE`` holds known answers, one ``{"input": ..., "answer": ...}`` per line. For a task
  in it, nothing else counts.
- Else the mode's answer counts as right when the mode voted, so two of its runs agreed on it.
- Else the pair is left out, unless ``--unchecked`` trusts every answer the mode returned. That
  teaches the mode's mistakes too.

Answers are compared as a vote compares them: JSON, a last line ``ANSWER: ...``, or a few words.
A longer text cannot be compared, so it is never called wrong and gives no preference. Tasks that
ask for a last line ``ANSWER: ...`` give the most pairs.

The mode's several agent runs become one conversation of one agent: the task, the plan as the
first words before the first tool call, every tool call the executor made with its result, and
the final answer. After a vote only the attempt whose answer was returned counts. Prompts between
the roles, drafts and reviews are left out. The recorded files keep them.
Each line also has ``pair`` and ``label`` (known, vote or unchecked). When training, count the loss
on the assistant's messages only, not on tool results.

The training sets hold the same prompts and tool results as the recorded files: keep them private.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)

from agent_runtime.patterns import pairs
from agent_runtime.patterns.plan_cover_verify import ballot

OUTPUT_TOOL = "final_result"  # Pydantic AI's tool for a structured answer

Chat = list[dict[str, Any]]


class Unusable(Exception):
    """The record cannot become a training example; the message says why."""


def same(left: str, right: str) -> bool | None:
    """Whether two answers agree; ``None`` when they cannot be compared."""
    if left.strip() == right.strip():
        return True
    one, other = ballot(left), ballot(right)
    return None if one is None or other is None else one == other


def known_answer(value: Any) -> str:
    """A known answer as an agent would end with it."""
    if not isinstance(value, str):
        return json.dumps(value)
    value = value.strip()
    return value if ballot(value) or "\n" in value else f"ANSWER: {value}"


def conversation(side: dict[str, Any], tools: list[dict[str, Any]]) -> tuple[Chat, Chat]:
    """One side as ``(prompt, reply)``: the attempt whose answer was returned."""
    if side.get("runs_missing"):
        raise Unusable(f"history {side['runs_missing'].split(':')[0]}")
    if side["state"] != "completed" or not side["output"]:
        raise Unusable("no answer")
    attempt = [run for run in side["runs"] if run["attempt"] == side["accepted"]]
    work = [run for run in attempt if run["role"] == "executor"]
    if not work:
        raise Unusable("no run of the executor")
    reply, instructions = _steps(work, {tool["name"] for tool in tools})
    plan = "".join(_plan(run) for run in attempt if run["role"] == "planner")
    if plan and reply:
        reply[0]["content"] = "\n\n".join(filter(None, [plan, reply[0]["content"]]))
    reply.append({"role": "assistant", "content": side["output"]})
    prompt: Chat = [{"role": "user", "content": side["input"]}]
    if instructions:
        prompt.insert(0, {"role": "system", "content": instructions})
    return prompt, reply


def _messages(run: dict[str, Any]) -> list[Any]:
    return ModelMessagesTypeAdapter.validate_python(run["messages"])


def _plan(run: dict[str, Any]) -> str:
    """What the planner gave: the lookups of ``plan_cover_verify``, or a text."""
    last = [m for m in _messages(run) if isinstance(m, ModelResponse)][-1]
    for part in last.parts:
        if isinstance(part, ToolCallPart) and part.tool_name.startswith(OUTPUT_TOOL):
            listed = part.args_as_dict().get("lookups") or []
            lines = [f"{n}. {x['tool']}: {x['purpose']}" for n, x in enumerate(listed, 1)]
            return "\n".join(["Plan:", *lines]) if lines else ""
    text = _text(last)
    return f"Plan:\n{text}" if text else ""


def _text(message: ModelResponse) -> str:
    return "".join(p.content for p in message.parts if isinstance(p, TextPart)).strip()


def _steps(work: list[dict[str, Any]], known: set[str]) -> tuple[Chat, str | None]:
    """The tool calls of the executor's runs with their results, and its instructions."""
    chat: Chat = []
    instructions = None
    count = 0
    for run in work:
        ids: dict[str, str] = {}  # the run's call id -> one that is unique in the conversation
        for message in _messages(run):
            if not isinstance(message, ModelResponse):
                instructions = instructions or message.instructions
                for part in message.parts:
                    if isinstance(part, ToolReturnPart | RetryPromptPart):
                        new = ids.pop(part.tool_call_id, None)
                        if new is not None:
                            content = part.model_response_str() if isinstance(
                                part, ToolReturnPart
                            ) else part.model_response()
                            chat.append({"role": "tool", "tool_call_id": new, "content": content})
                continue
            calls = []
            for part in message.parts:
                if not isinstance(part, ToolCallPart) or part.tool_name.startswith(OUTPUT_TOOL):
                    continue
                if part.tool_name not in known:
                    raise Unusable(f"no definition of tool {part.tool_name!r}")
                try:  # Pydantic AI replaces broken JSON, so what the model wrote is not known
                    part.args_as_dict(raise_if_invalid=True)
                except (ValueError, AssertionError):
                    raise Unusable("a call whose arguments are no JSON object") from None
                count += 1
                ids[part.tool_call_id] = f"call_{count}"
                calls.append(
                    {
                        "id": f"call_{count}",
                        "type": "function",
                        "function": {
                            "name": part.tool_name, "arguments": part.args_as_json_str(),
                        },
                    }
                )
            if calls:  # text without a call is a draft, or the answer
                chat.append({"role": "assistant", "content": _text(message), "tool_calls": calls})
        if ids:
            raise Unusable("a tool call without a result")
    return chat, instructions


def judge(
    mode: dict[str, Any], single: dict[str, Any], answers: dict[str, str], unchecked: bool
) -> tuple[str, bool | None]:
    """``(label, whether the single run is right)`` of a pair whose mode answer is right."""
    if mode["state"] != "completed" or not mode["output"]:
        raise Unusable("the mode gave no answer")
    truth = answers.get(mode["input"].strip())
    if truth is not None:
        right = same(mode["output"], truth)
        if not right:
            raise Unusable(
                "the mode's answer is wrong"
                if right is False
                else "the mode's answer cannot be compared with the known one"
            )
        label = "known"
    elif mode["voted"]:
        label, truth = "vote", mode["output"]
    elif unchecked:
        label, truth = "unchecked", mode["output"]
    else:
        raise Unusable("nothing says who is right")
    if single["state"] != "completed" or not single["output"]:
        return label, None
    return label, same(single["output"], truth)


def export(
    folder: Path, answers: dict[str, str], unchecked: bool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], Counter[str]]:
    """The two training sets, and how many pairs were used or left out and why."""
    sft: list[dict[str, Any]] = []
    preference: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for path in sorted(folder.glob("*.mode.json")):
        pair = path.name.removesuffix(".mode.json")
        other = folder / f"{pair}.single.json"
        if not other.exists():
            counts["left out: the single run has not finished"] += 1
            continue
        try:
            mode, single = (json.loads(p.read_text(encoding="utf-8")) for p in (path, other))
            if {mode["format"], single["format"]} != {pairs.FORMAT}:
                raise Unusable("unknown format")
            label, single_right = judge(mode, single, answers, unchecked)
            offered = single["tools"]  # both sides have the same executor
            if single.get("tools_missing"):
                raise Unusable("the tools' definitions could not be read")
            prompt, chosen = conversation(mode, offered)
        except Unusable as exc:
            counts[f"left out: {exc}"] += 1
            continue
        except (ValueError, KeyError, TypeError) as exc:
            counts[f"left out: unreadable ({type(exc).__name__})"] += 1
            continue
        about = {"pair": pair, "label": label}
        tools = [{"type": "function", "function": tool} for tool in offered]
        sft.append({"messages": [*prompt, *chosen], "tools": tools, **about})
        if single_right is not False:
            why = "both agree" if single_right else "the single run cannot be judged"
            counts[f"example only: {why}"] += 1
            continue
        try:
            _, rejected = conversation(single, offered)
        except Unusable as exc:
            counts[f"example only: single run: {exc}"] += 1
            continue
        preference.append(
            {"prompt": prompt, "chosen": chosen, "rejected": rejected, "tools": tools, **about}
        )
        counts["example and preference"] += 1
    return sft, preference, counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Turn recorded pairs into training sets.")
    parser.add_argument("--pairs", type=Path, default=pairs.directory())
    parser.add_argument("--answers", type=Path, help="known answers, JSON lines")
    parser.add_argument("--unchecked", action="store_true", help="trust every answer of the mode")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.pairs.is_dir():
        print(f"no directory {args.pairs}", file=sys.stderr)
        return 1
    answers: dict[str, str] = {}
    if args.answers:
        for line in args.answers.read_text(encoding="utf-8").splitlines():
            if line.strip():
                known = json.loads(line)
                answers[known["input"].strip()] = known_answer(known["answer"])
    sft, preference, counts = export(args.pairs, answers, args.unchecked)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("sft", sft), ("preference", preference)):
        with open(args.out / f"{name}.jsonl", "w", encoding="utf-8") as out:
            out.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        print(f"{name}.jsonl: {len(rows)}")
    for why, count in sorted(counts.items()):
        print(f"  {count} {why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
