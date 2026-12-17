"""Live provider smoke test (WP9). Manual: uses the owner's keys and calls real endpoints.

Runs the demo agent once per configured provider and reports whether multi-turn tool
calling worked: the model must call ``add`` and ``word_count`` and use both results.
Providers whose env vars are not set are skipped. Not part of the automated test suite.

    uv run python scripts/smoke_live.py [--provider ID ...]

Model IDs and base URLs come from env vars (see .env.example); look up current IDs on
the provider's catalog. Keep the results private; record only pass/fail per provider.
"""

from __future__ import annotations

import argparse
import asyncio
import re
from collections.abc import Callable
from typing import Any

from pydantic_ai.messages import ToolReturnPart

from agent_runtime import agents, config
from agent_runtime.contracts import AgentDef, ConfigError, RuntimeConfig

PROMPT = (
    "Use the add tool to compute 17 + 25, then use the word_count tool on the text "
    "'the quick brown fox jumps'. Reply with both numbers."
)


def states_both_results(answer: str) -> bool:
    """Whether ``answer`` states 42 and 5 as whole numbers: a 5 inside the prompt's own 25
    does not count."""
    return bool(re.search(r"\b42\b", answer)) and bool(
        re.search(r"\b(5|five)\b", answer, re.IGNORECASE)
    )


class NoDurability:
    """Just enough of TaskEngine to build an agent outside any durable engine."""

    def durability_capabilities(self) -> list[Any]:
        return []

    def checkpoint(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        return fn


async def check(provider_id: str, cfg: RuntimeConfig) -> tuple[str, str]:
    demo = cfg.agents["demo.assistant"]
    defn = AgentDef(
        id=f"smoke.{provider_id}",
        instructions=demo.instructions,
        model_profile=f"{provider_id}/chat",
        tools=demo.tools,
    )
    try:
        agent = agents.build(defn, cfg, NoDurability())  # type: ignore[arg-type]
    except ConfigError as exc:
        return "SKIP", str(exc)
    try:
        async with agent:
            result = await agent.run(PROMPT)
    except Exception as exc:  # report every provider, whatever fails
        return "FAIL", f"{type(exc).__name__}: {exc}"
    returns = {
        p.tool_name: p.content
        for m in result.all_messages()
        for p in m.parts
        if isinstance(p, ToolReturnPart)
    }
    problems = []
    if returns.get("add") != 42:
        problems.append(f"add returned {returns.get('add')!r}")
    if returns.get("word_count") != 5:
        problems.append(f"word_count returned {returns.get('word_count')!r}")
    if not states_both_results(result.output):
        problems.append("final answer does not contain both results")
    if problems:
        return "FAIL", "; ".join(problems)
    return "PASS", f"{len(result.all_messages())} messages"


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--provider", action="append", help="provider id (default: all)")
    args = parser.parse_args()
    cfg = config.load(config.config_dir())
    ids = args.provider or [p.id for p in cfg.providers.values() if p.adapter != "test"]
    failed = False
    for provider_id in ids:
        verdict, detail = await check(provider_id, cfg)
        failed |= verdict == "FAIL"
        print(f"{provider_id:20} {verdict:5} {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
