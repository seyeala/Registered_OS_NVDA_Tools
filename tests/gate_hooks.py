"""Gate check and commit callables for the WP22 tests (``tests.gate_hooks:<name>``).

``COMMITS`` lists the task id of every commit, ``PAYLOADS`` its payload; ``CHECKED`` the output
of every check.
"""

from __future__ import annotations

import time
from typing import Any

COMMITS: list[str | None] = []
PAYLOADS: list[dict[str, Any]] = []
CHECKED: list[str] = []


def needs_v2(payload: dict[str, Any]) -> tuple[bool, str]:
    """Passes from ``result v2`` on."""
    CHECKED.append(payload["output"])
    if payload["output"] == "result v1":
        return False, "v1 is not accepted"
    return True, "version accepted"


async def always_fails(payload: dict[str, Any]) -> dict[str, Any]:
    CHECKED.append(payload["output"])
    return {"passed": False, "report": "never good enough"}


def slow_pass(payload: dict[str, Any]) -> bool:
    time.sleep(0.5)
    return True


def bad_return(payload: dict[str, Any]) -> str:
    return "yes"


def commit(payload: dict[str, Any]) -> None:
    COMMITS.append(payload["task_id"])
    PAYLOADS.append(payload)


def reset() -> None:
    COMMITS.clear()
    PAYLOADS.clear()
    CHECKED.clear()
