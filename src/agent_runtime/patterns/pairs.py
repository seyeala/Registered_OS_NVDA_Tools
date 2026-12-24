"""Pair recording (ADR-0014): what two runs of one task did, saved as training data.

A task of a mode with ``pair: true`` is submitted twice: as asked, and as one run of the same
agent (``modes.pair``). Each side saves its own file, ``<pair id>.<side>.json``, in
``$AGENT_RT_PAIRS_DIR`` (default ``training_pairs`` in the worker's directory).
``scripts/export_pairs.py`` turns the files into training sets.

A file holds the task, the resolved mode, the state, the output or error, the usage, the models, the
executor's tool definitions, and every agent run's messages: prompts, answers, tool calls and
their full results. So it holds whatever the task and the tools held; keep the directory private.

Each agent run is saved with its role and its attempt (a vote does the task up to three times);
``accepted`` is the attempt whose answer was returned, and ``voted`` whether a vote chose it. The
tool definitions are in the single side's file only: asking the tools' servers takes time, and
nobody waits for that side. Both sides have the same executor.

``pack`` runs in workflow code and must stay deterministic; ``save`` is the recorded step. A file
that cannot be written is reported on stderr and never fails the task.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import tempfile
import zlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic_ai.messages import ModelMessagesTypeAdapter

from agent_runtime import agents
from agent_runtime.contracts import ContextSettings

__all__ = ["DEFAULT_DIR", "DIR_ENV", "FORMAT", "History", "directory", "pack", "save"]

DIR_ENV = "AGENT_RT_PAIRS_DIR"
DEFAULT_DIR = "training_pairs"
FORMAT = 1
# Of the packed history: Temporal refuses an activity argument above 2 MB.
MAX_PACKED_CHARS = 1_500_000
TOOLS_SECONDS = 30  # to ask an agent's MCP servers for their tools


@dataclass
class History:
    """What the agents of one task did."""

    runs: list[dict[str, Any]] = field(default_factory=list)
    attempt: int = 1  # the attempt in progress
    accepted: int = 1  # the one whose answer is returned
    voted: bool = False

    def add(self, role: str, agent: str, messages: Sequence[Any]) -> None:
        self.runs.append(
            {"role": role, "agent": agent, "attempt": self.attempt, "messages": list(messages)}
        )


def directory() -> Path:
    return Path(os.environ.get(DIR_ENV) or DEFAULT_DIR)


def _encode(data: dict[str, Any]) -> str:
    text = json.dumps(data, ensure_ascii=False)
    return base64.b64encode(zlib.compress(text.encode("utf-8", "replace"))).decode("ascii")


def pack(data: dict[str, Any], history: History) -> str:
    """``data`` and the history as compressed text. Runs that are too large or have no JSON form
    are left out, and ``runs_missing`` says why."""
    data = {**data, "accepted": history.accepted, "voted": history.voted}
    try:
        listed = [
            {**run, "messages": ModelMessagesTypeAdapter.dump_python(run["messages"], mode="json")}
            for run in history.runs
        ]
        packed = _encode({**data, "runs": listed})
        if len(packed) > MAX_PACKED_CHARS:  # the reader's prompts repeat the executor's results
            listed = [run for run in listed if run["role"] != "reader"]
            packed = _encode({**data, "runs": listed, "reader_runs_missing": "too large"})
        if len(packed) <= MAX_PACKED_CHARS:
            return packed
        why = f"too large: {len(packed)} characters packed"
    except (ValueError, TypeError) as exc:
        why = f"no JSON form: {type(exc).__name__}"
    return _encode({**data, "runs": [], "runs_missing": why})


async def save(spec: dict[str, Any], packed: str) -> dict[str, Any]:
    """Write one side's file. Runs as a recorded step; a second time writes the same file."""
    path = directory() / f"{spec['id']}.{spec['side']}.json"
    try:
        data = json.loads(zlib.decompress(base64.b64decode(packed)))
        if spec["side"] == "single":
            data |= await _tools(data)
        saved = datetime.now(UTC).isoformat(timespec="seconds")
        data = {"format": FORMAT, **spec, "saved_at": saved, **data}
        await asyncio.to_thread(_write, path, json.dumps(data, ensure_ascii=False, indent=1))
    except Exception as exc:  # noqa: BLE001 - recording must never fail the task
        print(f"agent_runtime: cannot save pair file {str(path)!r}: {exc!r}", file=sys.stderr)
        return {"saved": False}
    return {"saved": True}


async def _tools(data: dict[str, Any]) -> dict[str, Any]:
    """Every tool the executor was offered; without them if a server does not answer."""
    settings = ContextSettings.model_validate(data["mode"]["context"])
    try:
        async with asyncio.timeout(TOOLS_SECONDS):
            return {"tools": await agents.offered_tools(data["executor"], settings)}
    except Exception as exc:  # noqa: BLE001 - loses only the definitions
        return {"tools": [], "tools_missing": f"{type(exc).__name__}: {exc}"}


def _write(path: Path, text: str) -> None:
    """Whole or not at all, readable by this user only."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, suffix=".part")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(name, path)
    except BaseException:
        os.unlink(name)
        raise
