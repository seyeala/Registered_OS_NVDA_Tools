"""Live check of the NVIDIA retrieval tools (WP16). Manual: uses the owner's key and calls
real endpoints.

For each tools.yaml entry of kind nvidia-embedding or nvidia-rerank, whatever its status,
builds the tool as the runtime does and has a scripted model call it once, through an agent,
with a fixed question and three passages, one of which answers it. PASS: the call succeeds,
the result has the documented shape, and the answering passage comes first. SKIP: an env var
the entry names is unset or empty. Anything else, an invalid URL or entry included, is FAIL.
Not part of the automated test suite.

    uv run python scripts/smoke_nvidia_retrieval.py [--tool ID ...]

One call of the embedding tool sends two requests (the question, then the passages); one
call of the rerank tool sends one. URLs, model ids and the key come from env vars (see
.env.example and docs/SMOKE_TEST.md). Keep the results private; record only pass/fail per
tool, with the date and model id.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import config, tools
from agent_runtime.contracts import AgentDef, ConfigError, RuntimeConfig, ToolEntry
from agent_runtime.tools.nvidia_retrieval import env_vars, tool_name

KINDS = {"nvidia-embedding": "similarity", "nvidia-rerank": "logit"}  # kind -> score field
QUESTION = "Which planet is known as the Red Planet?"
PASSAGES = [
    "Bananas are a good source of potassium and vitamin B6.",
    "Mars is called the Red Planet because iron oxide on its surface makes it look reddish.",
    "The Pacific Ocean is the largest and deepest ocean on Earth.",
]
ANSWER = 1  # the index of the passage that answers QUESTION


def _returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]


def call_once(name: str) -> FunctionModel:
    """A model that calls tool ``name`` once with QUESTION and PASSAGES, then stops."""

    def script(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if not _returns(messages):
            args = {"query": QUESTION, "passages": PASSAGES}
            return ModelResponse(parts=[ToolCallPart(name, args, "live-1")])
        return ModelResponse(parts=[TextPart("done")])

    return FunctionModel(script)


async def check(entry: ToolEntry, cfg: RuntimeConfig) -> tuple[str, str]:
    try:
        unset = [name for name in env_vars(entry) if not os.environ.get(name)]
    except ConfigError as exc:  # the entry itself is wrong
        return "FAIL", str(exc)
    if unset:
        return "SKIP", f"not set: {', '.join(unset)}"
    # The live check comes before an entry is enabled, so build it as if it were.
    enabled = entry.model_copy(update={"status": "enabled"})
    probe_cfg = cfg.model_copy(update={"tools": {**cfg.tools, entry.id: enabled}})
    probe = AgentDef(
        id=f"smoke.{entry.id}", instructions="", model_profile="test/chat", tools=[entry.id]
    )
    try:
        toolsets = tools.build_toolsets(probe, probe_cfg, lambda fn: fn)
    except ConfigError as exc:
        return "FAIL", str(exc)
    agent = Agent(call_once(tool_name(entry.id)), name=probe.id, toolsets=toolsets)
    try:
        result = await agent.run("go")
    except Exception as exc:  # report every tool, whatever fails
        return "FAIL", f"{type(exc).__name__}: {exc}"
    (returned,) = _returns(result.all_messages())
    if returned.outcome != "success":
        return "FAIL", str(returned.content)
    hits: Any = returned.content
    score = KINDS[entry.kind]
    if not isinstance(hits, list) or not hits or any(
        not isinstance(h, dict) or set(h) != {"index", "text", score} for h in hits
    ):
        return "FAIL", f"unexpected result shape: {hits!r}"
    model = os.environ.get(entry.model_env or "", "?")
    ranked = ", ".join(f"{h['index']} ({score} {h[score]})" for h in hits)
    if hits[0]["index"] != ANSWER:
        return "FAIL", f"{model}: passage {ANSWER} should come first; got {ranked}"
    return "PASS", f"{model}: {ranked}"


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tool", action="append", help="tool entry id (default: all)")
    args = parser.parse_args()
    cfg = config.load(config.config_dir())
    entries = [t for t in cfg.tools.values() if t.kind in KINDS]
    if args.tool:
        unknown = set(args.tool) - {t.id for t in entries}
        if unknown:
            parser.error(f"not an NVIDIA retrieval tool entry: {sorted(unknown)}")
        entries = [t for t in entries if t.id in args.tool]
    failed = False
    for entry in entries:
        verdict, detail = await check(entry, cfg)
        failed |= verdict == "FAIL"
        print(f"{entry.id:28} {verdict:5} {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
