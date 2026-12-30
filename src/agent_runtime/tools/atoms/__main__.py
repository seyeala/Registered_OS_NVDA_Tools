"""The job service of the tools for atoms: one question in, one answer out, both JSON.

    python atoms submit | status | find      reads the question from its input
    python atoms work <job>                  what submit starts, and nobody else should

Settings: ``$ATOMS_HOME`` holds the pseudopotentials (``pseudo``), the model (``models``) and the
jobs (``jobs``). ``$ATOMS_ML_PYTHON`` is the Python with NVIDIA ALCHEMI, ``$ATOMS_CORES`` how many
cores a calculation may use, ``$ATOMS_HOURS`` how long.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
HOME = Path(os.environ.get("ATOMS_HOME") or Path.home() / "atoms")
JOBS = HOME / "jobs"
ENDED = ("completed", "failed")
MOST = {"dft": 40, "phonons": 12, "relax": 400}  # atoms in the smallest cell
QUICK = {"dft": 4, "phonons": 2}  # more atoms than this take half an hour or more


def _code() -> str:
    return hashlib.sha256(b"".join(p.read_bytes() for p in sorted(HERE.glob("*.py")))).hexdigest()


def _write(folder: Path, **news: Any) -> None:
    part = folder / f".state-{os.getpid()}"
    part.write_text(json.dumps(news))
    os.replace(part, folder / "state.json")


def _plain(value: Any) -> Any:
    """numpy's numbers and tables as Python's own."""
    return value.tolist()


def _state(folder: Path) -> dict[str, Any]:
    try:
        state: dict[str, Any] = json.loads((folder / "state.json").read_text())
    except (OSError, ValueError):
        return {"state": "none"}
    if state["state"] not in ENDED and not _runs(folder):
        return {"state": "failed", "error": "it was cut off; ask again to start it anew"}
    return state


def _runs(folder: Path) -> bool:
    """A worker holds its job's lock as long as it lives."""
    with open(folder / "lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def _ahead(folder: Path) -> int:
    """How many jobs of the same lane run or came before this one."""
    lane, came = _lane(folder), (folder / "case.json").stat().st_mtime
    others = (p for p in JOBS.glob("job_*") if p != folder and _lane(p) == lane)
    return sum((p / "case.json").stat().st_mtime < came and _state(p)["state"] in
               ("queued", "running") for p in others)  # fmt: skip


def _lane(folder: Path) -> str:
    try:
        return (folder / "lane").read_text()
    except OSError:
        return ""


def _check(case: dict[str, Any]) -> str:
    """Refuses what can not be done; says in which lane the rest waits for its turn."""
    import crystal as kit

    if case["kind"] == "dft":
        import dft

        atoms = kit.build(case["crystal"])
        most = MOST["phonons" if "phonons" in case["want"] else "dft"]
        if len(atoms) > most:
            raise ValueError(f"its smallest cell has {len(atoms)} atoms, and {most} are the most "
                             "for this")  # fmt: skip
        if missing := set(atoms.get_chemical_symbols()) - set(dft.library(HOME)):
            raise ValueError(f"there is no pseudopotential for {', '.join(sorted(missing))}")
        quick = len(atoms) <= QUICK["phonons" if "phonons" in case["want"] else "dft"]
        return "dft-quick" if quick else "dft-long"
    for i, spec in enumerate(case["crystals"], 1):
        try:
            atoms = kit.build(spec)
        except ValueError as error:
            raise ValueError(f"crystal {i}: {error}") from None
        if len(atoms) > MOST["relax"]:
            raise ValueError(f"crystal {i} has {len(atoms)} atoms; {MOST['relax']} are the most")
    return "relax"


def submit(case: dict[str, Any]) -> dict[str, Any]:
    """The same case is the same job, and is not calculated twice."""
    lane = _check(case)
    key = json.dumps([case, _code()], sort_keys=True)
    folder = JOBS / f"job_{hashlib.sha256(key.encode()).hexdigest()[:12]}"
    folder.mkdir(parents=True, exist_ok=True)
    with open(JOBS / ".submit", "a") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        if _state(folder)["state"] in ("none", "failed"):
            (folder / "case.json").write_text(json.dumps(case))
            (folder / "lane").write_text(lane)
            _write(folder, state="queued")
            worker = os.environ.get("ATOMS_ML_PYTHON") if case["kind"] == "relax" else None
            with open(folder / "log", "w") as log, open(folder / "lock", "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)  # the worker inherits it, so none is lost
                subprocess.Popen(
                    [worker or sys.executable, str(HERE), "work", folder.name],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                    pass_fds=[lock.fileno()], cwd=folder,
                )  # fmt: skip
        return {"job_id": folder.name, "state": _state(folder)["state"]}


def status(question: dict[str, Any]) -> dict[str, Any]:
    folder = JOBS / Path(question["job_id"]).name
    end = time.time() + min(float(question.get("wait", 0)), 50)
    state = _state(folder)
    if state["state"] == "none":
        raise ValueError(f"there is no job {question['job_id']!r}")
    while state["state"] not in ENDED and time.time() < end:
        time.sleep(0.5)
        state = _state(folder)
    if "began" in state:  # till now, not till the step began, or a long step looks stuck
        state["minutes"] = _minutes(state.pop("began"))
        done = sum(p.stat().st_size > 0 for p in (folder / "work").glob("phonons/dyn[1-9]*"))
        if done:
            state["wave_vectors_done"] = done
    if state["state"] == "queued":
        state["jobs_before_it"] = _ahead(folder)
    if state["state"] == "completed":
        state["report"] = json.loads((folder / "report.json").read_text())
        state["files"] = {
            p.name: base64.b64encode(p.read_bytes()).decode()
            for p in sorted((folder / "out").iterdir())
        }
    return state


def work(name: str) -> None:
    folder = JOBS / name
    case = json.loads((folder / "case.json").read_text())
    kind = case["kind"]
    try:
        # One of a lane at a time. Long calculations have their own, or they hold up the quick ones.
        with open(JOBS / f".{_lane(folder)}", "a") as turn:
            fcntl.flock(turn, fcntl.LOCK_EX)
            began = time.time()

            def say(step: str) -> None:
                _write(folder, state="running", step=step, began=began)

            say("starting")
            for part in ("out", "work"):
                shutil.rmtree(folder / part, ignore_errors=True)
                (folder / part).mkdir()
            if kind == "dft":
                import dft as solver
            else:
                import relax as solver  # type: ignore[no-redef]
            deadline = began + 3600 * float(os.environ.get("ATOMS_HOURS", "12"))
            report = solver.solve(case, HOME, folder / "work", folder / "out", deadline, say)
            (folder / "report.json").write_text(json.dumps(report, default=_plain))
            shutil.rmtree(folder / "work", ignore_errors=True)
            _write(folder, state="completed", minutes=_minutes(began))
    except Exception as error:
        traceback.print_exc()
        text = str(error).replace(str(HOME), "~")[:400] or type(error).__name__
        _write(folder, state="failed", error=text)


def _minutes(began: float) -> float:
    return round((time.time() - began) / 60, 1)


def find(question: dict[str, Any]) -> dict[str, Any]:
    import find as measured

    return measured.find(question)


def main() -> None:
    order = sys.argv[1]
    if order == "work":
        work(sys.argv[2])
        return
    try:
        answer = {"submit": submit, "status": status, "find": find}[order](json.load(sys.stdin))
        print(json.dumps({"ok": True, **answer}))
    except ValueError as error:
        print(json.dumps({"ok": False, "error": str(error)}))


if __name__ == "__main__":
    main()
