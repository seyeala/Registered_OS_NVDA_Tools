"""A side-effecting, idempotent tool for the kill-and-resume test.

It appends one line per call to ``$COUNTER_FILE`` and then sleeps ``$COUNTER_SLEEP``
seconds, so the test can kill the worker mid-step. The line is keyed on the run id, run
step and tool call id, which stay the same when a durable run recovers, so a step that
runs again after a crash does not write a second line.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from pydantic_ai import RunContext


async def append_count(ctx: RunContext, n: int) -> str:
    """Record call number n."""
    key = f"{ctx.run_id}:{ctx.run_step}:{ctx.tool_call_id}"
    path = Path(os.environ["COUNTER_FILE"])
    seen = path.read_text().splitlines() if path.exists() else []
    if not any(line.endswith(key) for line in seen):
        with path.open("a") as f:
            f.write(f"{n} {key}\n")
            f.flush()
            os.fsync(f.fileno())
    await asyncio.sleep(float(os.environ.get("COUNTER_SLEEP", "0")))
    return f"recorded {n}"
