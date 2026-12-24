"""The I/O of the verifier gate (ADR-0011 layer 5): its checks and its commit.

``run_step`` is the one function engines run as a recorded step (a DBOS step, a Temporal
activity), so a recovered task replays a check's result instead of running it again. Its
arguments and result are JSON values.

- ``run_step("check", check, payload)``: ``check`` is a ``GateCheck`` as a dict. A command runs
  (argv, no shell) in the directory ``gate.cwd_env`` names, with the executor's output on stdin;
  exit status 0 passes, and the end of its output is the report. A callable
  (``pkg.module:function``, sync or async) gets the payload and returns a bool, a
  ``(passed, report)`` pair or a ``{"passed", "report"}`` mapping. Returns
  ``{"passed": bool, "report": str}``.
- ``run_step("commit", {"call": ...}, payload)``: calls the commit callable once with the
  payload; returns ``{}``.
- ``run_step("tools", {"agent": ref}, payload)``: no part of the gate; lists an agent's tools for
  pattern ``plan_cover_verify`` (``agents.tool_catalog``). Returns ``{"tools": [...]}``.
- ``run_step("pages", {"urls": [...]}, payload)``: for the same pattern, the text of web pages.
- ``run_step("pair", {"id", "side"}, {"packed": ...})``: no part of the gate either; saves the
  history of one side of a recorded pair (``patterns.pairs``).

The payload is ``{task_id, input, output}`` (``patterns.gate_step`` adds ``task_id``). A command
that cannot start or runs past its timeout fails its check; a callable that raises fails the
task, as does a callable that cannot be imported (``execute_verify.check`` already refuses that
at submission). A command runs in its own process group, which is killed when the command
exits or times out, so nothing it started outlives the check. Only the last
``MAX_REPORT_CHARS`` of its output are kept. A sync callable runs in a thread.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import os
import signal
from collections import deque
from collections.abc import Mapping
from typing import Any

from agent_runtime import agents
from agent_runtime.contracts import ConfigError, GateCheck
from agent_runtime.patterns import pairs

__all__ = ["MAX_REPORT_CHARS", "resolve", "run_step"]

# Characters kept from the end of a check's report.
MAX_REPORT_CHARS = 4000
READ_CHUNK = 65536
EXIT_POLL_SECONDS = 0.05
DRAIN_SECONDS = 5  # reading the rest of the output once the command's group is stopped


async def run_step(kind: str, spec: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    if kind == "check":
        check = GateCheck.model_validate(spec["check"])
        if check.call is not None:
            passed, report = _check_result(check.id, await _call(check.call, payload))
            report = _tail(report)
        else:  # the end of its output is kept as it is read
            passed, report = await _command(check, spec.get("cwd_env"), payload["output"])
        return {"passed": passed, "report": report}
    if kind == "commit":
        await _call(spec["call"], payload)
        return {}
    if kind == "tools":  # not a gate's: pattern plan_cover_verify lists the executor's tools
        return {"tools": await agents.tool_catalog(spec["agent"])}
    if kind == "pages":  # not a gate's either: the pages a program read, for a second reading
        return {"pages": await agents.page_texts(spec["urls"])}
    if kind == "pair":
        return await pairs.save(spec, payload["packed"])
    raise ValueError(f"unknown gate step {kind!r}")


def _import(spec: str) -> Any:
    module_name, _, name = spec.partition(":")
    try:
        target = getattr(importlib.import_module(module_name), name)
    except (ImportError, AttributeError) as exc:
        raise ConfigError(f"gate callable {spec!r} cannot be imported: {exc}") from None
    if not callable(target):
        raise ConfigError(f"gate callable {spec!r} is not callable")
    return target


async def _call(spec: str, payload: dict[str, Any]) -> Any:
    target = _import(spec)
    if inspect.iscoroutinefunction(target):
        return await target(dict(payload))
    # A sync callable (tests, a build) runs in a thread, so it does not stall the event loop
    # that runs other tasks' workflows and model requests.
    result = await asyncio.to_thread(target, dict(payload))
    if inspect.isawaitable(result):
        result = await result
    return result


def resolve(spec: str) -> None:
    """Raise ConfigError unless the callable ``spec`` can be imported."""
    _import(spec)


def _check_result(check_id: str, result: Any) -> tuple[bool, str]:
    if isinstance(result, bool):
        return result, ""
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], bool):
        return result[0], str(result[1])
    if isinstance(result, Mapping) and isinstance(result.get("passed"), bool):
        return result["passed"], str(result.get("report", ""))
    raise ConfigError(
        f"gate check {check_id!r} must return a bool, a (passed, report) pair or a "
        f"{{'passed', 'report'}} mapping, not {type(result).__name__}"
    )


async def _command(check: GateCheck, cwd_env: str | None, output: str) -> tuple[bool, str]:
    cwd = None
    if cwd_env is not None:
        cwd = os.environ.get(cwd_env)
        if not cwd:
            raise ConfigError(f"gate check {check.id!r}: environment variable {cwd_env} is unset")
    shown = " ".join(check.command)
    try:
        proc = await asyncio.create_subprocess_exec(
            *check.command,
            cwd=cwd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            # Its own process group, so a timeout stops the children it starts too (a shell,
            # make, a test runner), which would otherwise hold its output open.
            start_new_session=True,
        )
    except OSError as exc:
        return False, f"check `{shown}` could not start: {exc}"
    assert proc.stdin is not None and proc.stdout is not None
    tail: deque[str] = deque()
    size = 0  # characters in tail
    total = 0  # characters read

    async def feed() -> None:
        try:
            proc.stdin.write(output.encode())
            await proc.stdin.drain()
            proc.stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the command did not read its input

    async def drain() -> None:
        nonlocal size, total
        while chunk := await proc.stdout.read(READ_CHUNK):
            tail.append(chunk.decode(errors="replace"))
            size += len(tail[-1])
            total += len(tail[-1])
            while size - len(tail[0]) > MAX_REPORT_CHARS:  # keep only the end
                size -= len(tail.popleft())

    async def exited() -> None:
        # Not proc.wait(): it also waits for the output pipe to close, which a child the
        # command left running holds open.
        while proc.returncode is None:
            await asyncio.sleep(EXIT_POLL_SECONDS)

    io = asyncio.gather(feed(), drain())
    try:
        await asyncio.wait_for(exited(), timeout=check.timeout_seconds)
    except TimeoutError:
        return False, f"check `{shown}` ran past {check.timeout_seconds} s and was stopped"
    finally:
        _stop(proc)  # its children too; closes the pipe
        try:
            await asyncio.wait_for(asyncio.shield(io), timeout=DRAIN_SECONDS)
        except TimeoutError:
            io.cancel()
    text = _tail("".join(tail), total)
    if proc.returncode == 0:
        return True, text
    return False, f"check `{shown}` FAILED (exit {proc.returncode}):\n{text}"


def _stop(proc: asyncio.subprocess.Process) -> None:
    """Kill the command's whole process group: what is left of it after it exited, timed out,
    or the step was cancelled."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _tail(report: str, total: int | None = None) -> str:
    """The last ``MAX_REPORT_CHARS`` of a report of ``total`` characters (``report`` may be
    only its end), with a note of how many were cut."""
    total = len(report) if total is None else total
    if total <= MAX_REPORT_CHARS:
        return report
    return f"...[{total - MAX_REPORT_CHARS} characters cut]\n{report[-MAX_REPORT_CHARS:]}"
