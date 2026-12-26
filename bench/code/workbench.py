"""Tools for the coding benchmark (bench/code/README.md): an agent reads a small Python project and
tries changes to it, always on a fresh copy.

Nothing here changes a project. ``run_tests`` puts the project's files and the agent's changes into
a new container without network (``agent_runtime.tools.sandbox``), runs the project's tests there
and, if asked, a program of the agent's. The changed files are kept under an id made from their
content, in ``$BENCH_CODE_STORE``: later calls build on an id, and an agent's answer is one. So two
tries at one task cannot disturb each other, and calling a tool twice does no harm.

The hidden tests (``tasks/<task>/hidden``) are never given to a tool; only ``score.py`` runs them.
"""

from __future__ import annotations

import difflib
import functools
import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import BaseModel, Field

from agent_runtime.contracts import ToolEntry
from agent_runtime.tools import sandbox

TASKS = Path(__file__).parent / "tasks"
STORE_ENV = "BENCH_CODE_STORE"
IMAGE = "python:3.12-slim"
ROOT = "/tmp/project"  # in the container
SECONDS = 60  # for the container
PART_SECONDS = 25  # for the tests, and for the program
MAX_LINES = 400  # of one read
MAX_REPORT = 8000  # characters of a test report or of a program's output
MARK = "==== result "

_ANSWER = re.compile(r"ANSWER:[\s*`]*([0-9a-f]{12})\b")
_PROJECT = re.compile(r"^Project: ([a-z0-9-]+)$", re.MULTILINE)

# Runs in the container: writes the files, runs the tests, then the program.
DRIVER = """
import json, os, subprocess, sys
job = json.loads({job!r})
root = job["root"]
for path, text in job["files"].items():
    full = os.path.join(root, *path.split("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8", newline="") as f:
        f.write(text)
env = dict(os.environ, PYTHONPATH=root, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
def go(name, argv):
    try:
        done = subprocess.run([sys.executable, "-X", "utf8", *argv], cwd=root, env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=job["seconds"])
        code, text = done.returncode, done.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as late:
        code, text = 124, (late.stdout or b"").decode("utf-8", "replace")
        text += "\\n[stopped: it ran longer than " + str(job["seconds"]) + " seconds]"
    if len(text) > job["most"]:
        half = job["most"] // 2
        text = text[:half] + "\\n...[cut]...\\n" + text[-half:]
    print({mark!r} + json.dumps([name, code, text]), flush=True)
go("tests", ["-m", "unittest", "discover", "-s", "tests", "-t", "."])
if job["program"]:
    with open(os.path.join(root, "_program.py"), "w", encoding="utf-8") as f:
        f.write(job["program"])
    go("program", ["_program.py"])
"""


class Change(BaseModel):
    """One change to one file: ``old`` replaced by ``new``, or the whole file by ``content``."""

    path: str = Field(description="The file, e.g. shop/cart.py")
    old: str = Field(
        default="", description="Text to replace, exactly as in the file; it must occur once"
    )
    new: str = Field(default="", description="The text to put there instead")
    content: str | None = Field(
        default=None, description="Instead of old and new: the whole text of a new or changed file"
    )


class Refused(ValueError):
    """What the agent asked for cannot be done; the message says why."""


@functools.cache
def _read(task: str, part: str) -> dict[str, str]:
    if not re.fullmatch(r"[a-z0-9-]+", task) or not (TASKS / task).is_dir():
        raise Refused(f"there is no project {task!r}; its name is in the task")
    root = TASKS / task / part
    return {
        file.relative_to(root).as_posix(): file.read_text(encoding="utf-8")
        for file in sorted(root.rglob("*"))
        if file.is_file() and "__pycache__" not in file.parts
    }


def original(task: str) -> dict[str, str]:
    return dict(_read(task, "project"))


def _saved(task: str, version: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", version):
        raise Refused(f"{version!r} is not the id of a version")
    store = os.environ.get(STORE_ENV)
    if not store:
        raise RuntimeError(f"${STORE_ENV} is not set")
    return Path(store) / task / f"{version}.json"


def load(task: str, version: str) -> dict[str, str]:
    """All files of a version; an empty ``version`` is the project as it was."""
    files = original(task)
    if version:
        file = _saved(task, version)
        if not file.is_file():
            raise Refused(f"project {task!r} has no version {version!r}")
        files |= json.loads(file.read_text(encoding="utf-8"))
    return files


def save(task: str, files: dict[str, str]) -> str:
    """Keep what differs from the project under an id made from it."""
    before = original(task)
    changed = {p: t for p, t in sorted(files.items()) if before.get(p) != t}
    text = json.dumps(changed, ensure_ascii=False, sort_keys=True)
    version = hashlib.sha256(f"{task}\n{text}".encode()).hexdigest()[:12]
    file = _saved(task, version)
    file.parent.mkdir(parents=True, exist_ok=True)
    part = file.with_suffix(f".{os.getpid()}.{os.urandom(4).hex()}.part")
    part.write_text(text, encoding="utf-8")
    part.replace(file)
    return version


def apply(files: dict[str, str], changes: list[Change]) -> dict[str, str]:
    files = dict(files)
    for number, change in enumerate(changes, 1):
        path = PurePosixPath(change.path)
        if path.is_absolute() or ".." in path.parts or "\\" in change.path or not path.name:
            raise Refused(f"change {number}: {change.path!r} is not a path inside the project")
        name = path.as_posix()
        if change.content is not None:
            files[name] = change.content
            continue
        if name not in files:
            raise Refused(f"change {number}: there is no file {name!r}; give content for a new one")
        found = files[name].count(change.old) if change.old else 0
        if found != 1:
            raise Refused(
                f"change {number}: old occurs {found} times in {name!r}, not once; copy it exactly "
                "from the file, with its spaces, and enough of it to be unique"
            )
        files[name] = files[name].replace(change.old, change.new)
    return files


async def execute(code: str) -> str:
    """Run a program in a new container; its output."""
    entry = ToolEntry(
        id="bench.run_tests", kind="python-sandbox", target=IMAGE, effects="execute",
        timeout_seconds=SECONDS, approval="never", status="enabled",
    )
    result = await sandbox.make_tool(entry)(code)
    if MARK not in result["stdout"]:
        raise Refused(result.get("note") or f"the run failed: {result['stderr'][-1000:]}")
    return result["stdout"]


async def results(files: dict[str, str], program: str = "") -> dict[str, tuple[int, str]]:
    """Exit code and output of the tests, and of ``program`` if there is one."""
    job = {"files": files, "program": program, "most": MAX_REPORT, "root": ROOT,
           "seconds": PART_SECONDS}
    out = await execute(DRIVER.format(job=json.dumps(job), mark=MARK))
    lines = [line[len(MARK):] for line in out.splitlines() if line.startswith(MARK)]
    return {name: (code, text) for name, code, text in map(json.loads, lines)}


# -- the tools ---------------------------------------------------------------------------


def list_files(project: str, version: str = "") -> dict[str, Any]:
    """The files of a project, with their number of lines.

    Args:
        project: The project's name, from the task.
        version: The id of a version made with run_tests; empty for the project as it was.
    """
    try:
        return {"files": {p: t.count("\n") + 1 for p, t in sorted(load(project, version).items())}}
    except Refused as exc:
        return {"error": str(exc)}


def read_file(project: str, path: str, version: str = "", start: int = 1) -> dict[str, Any]:
    """The text of one file.

    Args:
        project: The project's name, from the task.
        path: The file, as list_files names it.
        version: The id of a version made with run_tests; empty for the project as it was.
        start: The first line to show; a long file is shown in parts.
    """
    try:
        files = load(project, version)
    except Refused as exc:
        return {"error": str(exc)}
    if path not in files:
        return {"error": f"there is no file {path!r}; list_files names them all"}
    lines = files[path].splitlines(keepends=True)
    first = max(1, start)
    shown = lines[first - 1 : first - 1 + MAX_LINES]
    result: dict[str, Any] = {"text": "".join(shown)}
    if first - 1 + len(shown) < len(lines):
        result["next_start"] = first + len(shown)
    return result


async def run_tests(
    project: str, changes: list[Change], version: str = "", program: str = ""
) -> dict[str, Any]:
    """Make a new version of the project and run its tests on it, in a fresh copy. Returns the id
    of the new version, which you use to build on it, and to hand it in.

    Args:
        project: The project's name, from the task.
        changes: The changes to make, in order; an empty list runs what is there.
        version: The id of the version to change; empty for the project as it was.
        program: A Python program to run after the tests, from the project's folder, for example
            to try a case the tests do not cover. It can import the project. Print what you want
            to see. It does not become part of the version.
    """
    try:
        files = apply(load(project, version), changes)
        made = save(project, files)
        done = await results(files, program)
    except Refused as exc:
        return {"error": str(exc)}
    out: dict[str, Any] = {"version": made}
    for name, (code, text) in done.items():
        out[name] = {"exit_code": code, "output": text}
    return out


def show_changes(project: str, version: str) -> dict[str, Any]:
    """What a version changed, as a diff against the project as it was.

    Args:
        project: The project's name, from the task.
        version: The id of the version.
    """
    try:
        before, after = original(project), load(project, version)
    except Refused as exc:
        return {"error": str(exc)}
    parts = []
    for path in sorted(after):
        old, new = before.get(path, ""), after[path]
        if old != new:
            parts += difflib.unified_diff(
                old.splitlines(), new.splitlines(), f"before/{path}", f"after/{path}", lineterm=""
            )
    return {"diff": "\n".join(parts) or "(no change)"}


# -- the check of mode "verify" ----------------------------------------------------------


def handed_in(output: str) -> str | None:
    """The id in the last ``ANSWER:`` line."""
    found = _ANSWER.findall(output)
    return found[-1] if found else None


async def check(payload: dict[str, Any]) -> tuple[bool, str]:
    """Gate check: the answer names a version, and the project's own tests pass on it."""
    task = _PROJECT.search(payload["input"])
    version = handed_in(payload["output"])
    if task is None or version is None:
        return False, "The answer must end with one line: ANSWER: <id of the version>"
    try:
        code, text = (await results(load(task[1], version)))["tests"]
    except Refused as exc:
        return False, str(exc)
    return code == 0, text
