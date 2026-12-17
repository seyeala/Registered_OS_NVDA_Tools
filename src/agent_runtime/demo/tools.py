"""Demo tools referenced from config/tools.yaml."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic_ai import RunContext

# The file demo.save_note appends to: $AGENT_RT_DEMO_NOTES, else this file in the working directory.
NOTES_ENV = "AGENT_RT_DEMO_NOTES"
DEFAULT_NOTES = "demo_notes.txt"


def word_count(text: str) -> int:
    """Count the words in a piece of text."""
    return len(text.split())


def shout(text: str) -> str:
    """Return the text in upper case. Registered with status: proposed, so never loaded."""
    return text.upper()


async def save_note(ctx: RunContext, text: str) -> str:
    """Save a note for later.

    Registered with effects: write (so it is checkpointed) and approval: always (so it runs only
    once someone approves the call). Each line ends with a key built from the run id, run step and
    tool call id, which a recovered run reuses, so a repeated step does not save the note twice.
    """
    path = Path(os.environ.get(NOTES_ENV) or DEFAULT_NOTES)
    key = f"{ctx.run_id}:{ctx.run_step}:{ctx.tool_call_id}"
    saved = path.read_text().splitlines() if path.exists() else []
    if not any(line.endswith(key) for line in saved):
        with path.open("a") as f:
            f.write(f"{' '.join(text.split())}\t{key}\n")
    return f"saved note: {text}"
