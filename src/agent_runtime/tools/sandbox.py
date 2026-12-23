"""Running code an agent wrote: tool kind ``python-sandbox`` (ADR-0013).

``run_python(code)`` runs a Python program in a new Docker container and returns its exit code and
output. ``target`` names the image, which must already be on the machine. The container has no
network, no files of the host, a read-only root with a small ``/tmp``, no privileges, and limits
on memory, processors, processes, time and output. It is deleted afterwards, so nothing carries
over to the next call.

``$AGENT_RT_DOCKER`` may hold the command that runs Docker, if it is not ``docker``: for example
``wsl -d Ubuntu -- docker``. Docker's own isolation is the boundary: a kernel or Docker flaw could
break it, so do not run it where that would be unacceptable.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import subprocess
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import IO, Annotated, Any

from pydantic import Field
from pydantic_ai import ToolFailed

from agent_runtime.contracts import ConfigError, ToolEntry
from agent_runtime.tools.nvidia_retrieval import tool_name

__all__ = ["DOCKER_ENV", "LIMITS", "MAX_OUTPUT_CHARS", "make_tool"]

DOCKER_ENV = "AGENT_RT_DOCKER"
MAX_CODE_CHARS = 100_000
MAX_OUTPUT_CHARS = 10_000  # of stdout and of stderr, each
START_SECONDS = 30  # allowed for Docker itself, on top of the program's time
KILLED = 137  # exit status of a process ended by SIGKILL
MAX_RUNNING = 4  # containers one worker runs at a time; further calls wait

_PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY")
LIMITS = [
    "--network=none",
    "--read-only",
    "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m",
    "--memory=512m",
    "--memory-swap=512m",
    "--cpus=1",
    "--pids-limit=64",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--user=65534:65534",
    "--log-driver=none",
    "--pull=never",
    # Docker would pass the proxies of the operator's Docker settings on to the program.
    *(f"--env={name}=" for upper in _PROXIES for name in (upper, upper.lower())),
]


# Its own threads: a slow program must not hold up those the event loop needs for itself.
_pool = ThreadPoolExecutor(MAX_RUNNING, thread_name_prefix="agent-rt-sandbox")


def make_tool(entry: ToolEntry) -> Callable[..., Any]:
    """The tool function of a ``python-sandbox`` entry. Raises ``ConfigError`` for a bad one."""
    image = entry.target
    if not image or image.startswith("-") or any(c.isspace() for c in image):
        raise ConfigError(f"python-sandbox tool {entry.id!r} needs a target: the Docker image")
    if entry.timeout_seconds < 1:
        raise ConfigError(f"python-sandbox tool {entry.id!r} needs a timeout_seconds of 1 or more")
    if entry.effects != "execute":
        raise ConfigError(f"python-sandbox tool {entry.id!r}: its effects are 'execute'")

    async def run_python(
        code: Annotated[str, Field(min_length=1, max_length=MAX_CODE_CHARS)],
    ) -> dict[str, Any]:
        """Run a Python 3 program and return its exit_code, stdout and stderr. Print what you want
        to see. It has the standard library only, no internet and no files, and keeps nothing
        between calls: put all the data it needs in the code.

        Args:
            code: The complete program.
        """
        return await asyncio.get_running_loop().run_in_executor(
            _pool, _run, entry.id, image, code, entry.timeout_seconds
        )

    run_python.__name__ = tool_name(entry.id)  # the tool name the model sees
    return run_python


def _run(tool: str, image: str, code: str, seconds: int) -> dict[str, Any]:
    try:
        docker = shlex.split(os.environ.get(DOCKER_ENV) or "docker")
    except ValueError as exc:
        raise ToolFailed(f"{tool}: ${DOCKER_ENV} is not a valid command") from exc
    name = f"agent-rt-{uuid.uuid4().hex}"
    # ``timeout`` runs inside, so an ordinary program ends even if this worker does not live to
    # stop it. A program that attacks ``timeout`` could go on then; see ADR-0013.
    program = ["timeout", "-s", "KILL", str(seconds), "python", "-I", "-X", "utf8", "-"]
    argv = [*docker, "run", "--rm", "-i", f"--name={name}", *LIMITS, image, *program]
    try:
        process = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
    except OSError as exc:
        raise ToolFailed(f"{tool}: cannot start Docker ({type(exc).__name__})") from exc
    outputs = [_Reader(process.stdout), _Reader(process.stderr)]
    too_late = threading.Event()
    late = threading.Timer(seconds + START_SECONDS, _stop, [docker, name, process, too_late])
    late.start()
    try:
        assert process.stdin is not None
        try:
            process.stdin.write(code.encode("utf-8", "replace"))
            process.stdin.close()
        except OSError:  # the program ended before it read all of its code
            pass
        status = process.wait()
        stdout, stderr = (reader.text() for reader in outputs)
    finally:
        late.cancel()
        if process.poll() is None:
            _stop(docker, name, process)
    if too_late.is_set() and status != KILLED:
        raise ToolFailed(f"{tool}: Docker did not answer in time")
    if status and not stdout and _docker_failed(docker, status, stderr):
        # What Docker says may name the host's paths: it goes to the operator, not to the model.
        raise ToolFailed(
            f"{tool}: Docker could not run the program (status {status}); is Docker running, and "
            f"is the image {image} on the machine?"
        )
    result = {"exit_code": status, "stdout": stdout, "stderr": stderr}
    if status == KILLED:
        result["note"] = (
            f"killed: most likely it ran longer than {seconds} seconds or used over 512 MB"
        )
    return result


def _docker_failed(docker: list[str], status: int, stderr: str) -> bool:
    """Whether Docker, not the program, gave this status. 125 to 127 are Docker's if it says so;
    with any other, Docker failed only if it cannot be reached at all."""
    if status in (125, 126, 127):
        return "docker:" in stderr.lower()
    try:
        asked = subprocess.run([*docker, "version"], capture_output=True, timeout=START_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return True
    return asked.returncode != 0


def _stop(
    docker: list[str],
    name: str,
    process: subprocess.Popen[bytes],
    too_late: threading.Event | None = None,
) -> None:
    """Remove the container and end its client."""
    if too_late is not None:
        too_late.set()
    try:
        subprocess.run([*docker, "rm", "-f", name], capture_output=True, timeout=START_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        pass
    process.kill()


class _Reader(threading.Thread):
    """Reads a pipe to its end, so the program never blocks, and keeps the start and the end."""

    def __init__(self, pipe: IO[bytes] | None) -> None:
        super().__init__(daemon=True)
        assert pipe is not None
        self._pipe, self._head, self._tail, self._size = pipe, b"", b"", 0
        self.start()

    def run(self) -> None:
        keep = 4 * MAX_OUTPUT_CHARS  # a UTF-8 character takes at most 4 bytes
        with self._pipe:
            while chunk := self._pipe.read1(65536):  # type: ignore[attr-defined]
                self._size += len(chunk)
                room = keep - len(self._head)
                self._head += chunk[: max(0, room)]
                self._tail = (self._tail + chunk[max(0, room) :])[-keep:]

    def text(self) -> str:
        self.join(START_SECONDS)
        whole = (self._head + self._tail).decode("utf-8", "replace")
        lost = self._size > len(self._head) + len(self._tail)
        if not lost and len(whole) <= MAX_OUTPUT_CHARS:
            return whole
        half = MAX_OUTPUT_CHARS // 2
        return f"{whole[:half]}\n...[output cut: {self._size} bytes in all]...\n{whole[-half:]}"
