"""A side-effecting, idempotent tool for the kill-and-resume test.

It appends one line per call to ``$COUNTER_FILE`` and then sleeps ``$COUNTER_SLEEP``
seconds, so the test can kill the worker mid-step. The line is keyed on the run id, run
step and tool call id, which stay the same when a durable run recovers, so a step that
runs again after a crash does not write a second line: the counter file shows that the tool
is idempotent.

With ``$COUNTER_EXEC_LOG`` set, every execution also appends ``n pid`` to that file, never
deduplicated: it shows which steps ran again, and in which worker process.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from pydantic_ai import RunContext


def _append(path: Path, line: str) -> None:
    with path.open("a") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())


async def append_count(ctx: RunContext, n: int) -> str:
    """Record call number n."""
    if log := os.environ.get("COUNTER_EXEC_LOG"):
        _append(Path(log), f"{n} {os.getpid()}\n")
    key = f"{ctx.run_id}:{ctx.run_step}:{ctx.tool_call_id}"
    path = Path(os.environ["COUNTER_FILE"])
    seen = path.read_text().splitlines() if path.exists() else []
    if not any(line.endswith(key) for line in seen):
        _append(path, f"{n} {key}\n")
    await asyncio.sleep(float(os.environ.get("COUNTER_SLEEP", "0")))
    return f"recorded {n}"
