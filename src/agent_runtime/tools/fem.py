"""Finite element analysis on the worker's machine (ADR-0019).

Python tools (``kind: python``) for an FEA service of the operator, a command that queues jobs and
answers in JSON, like the graphics service of ``media.py``. It solves cases (JSON) of registered,
tested equations, with NVIDIA Warp or CalculiX. ``fem_equations`` says which there are and how a
case looks, ``fem_solve`` queues one, and ``fem_result`` waits for it and fetches what it made.

An agent gets the equations that come with the service only: one that someone added is a Python
program, as is a CAD script. ``$AGENT_RT_FEA`` is the service's command; results go to
``$AGENT_RT_MEDIA_ROOT``.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field
from pydantic_ai import RunContext, ToolFailed

from agent_runtime.tools import media

__all__ = ["fem_equations", "fem_result", "fem_solve"]

SERVICE = {"env": "AGENT_RT_FEA", "name": "FEA"}
CASE = "fea-case/1"
MAX_STEPS = 30  # load steps whose numbers an answer holds; report.json has all

# How a case writes each kind of load. The service refuses any other form.
LOADS = {
    "force": {"type": "force", "on": "xmax", "total": "[a number for each component]", "unit": "N"},
    "prescribed": {
        "type": "prescribed",
        "on": "xmax",
        "component": "one of the components",
        "value": "a number",
        "unit": "the unit of that component",
    },
}

EquationId = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*(@\d+\.\d+\.\d+)?$")]


def _show(equation: str) -> dict[str, Any]:
    found = media._service("equation", "show", "--id", equation, **SERVICE)
    if found["source"] != "built-in":
        raise ToolFailed(f"{equation!r} is not one of the equations you can use")
    return found


def fem_equations(equation: EquationId | None = None) -> dict[str, Any]:
    """The equations fem_solve can solve. Without a name: a list of them. With one: what it covers
    and what not, its parameters with units and limits, its outputs, the registered materials for
    it, and an example, a complete case to change for your problem.

    Args:
        equation: The id of an equation, such as linear-elastic; leave it out for the list.
    """
    if equation is None:
        rows = media._service("equation", "list", **SERVICE)["equations"]
        keep = ("equation", "title", "engine", "state")
        return {"equations": [{k: r[k] for k in keep} for r in rows if r["source"] == "built-in"]}
    found = _show(equation)
    contract = found["contract"]
    test = contract["tests"][0]
    inputs = media._service("input", "list", **SERVICE)["inputs"]
    return {
        "state": found["state"],
        **{k: v for k, v in contract.items() if k not in ("schema", "tests")},
        "materials": [
            {k: row[k] for k in ("input", "title", "evidence")}
            for row in inputs
            if contract["id"] in row["applies_to"]
        ],
        "example": {
            "schema": CASE,
            "name": test["name"],
            "equation": {"id": contract["id"], "version": contract["version"]},
            **test["case"],
        },
        "load_forms": [form for kind, form in LOADS.items() if kind in contract["loads"]],
        "notes": "supports and loads act on a side (xmin, xmax, ymin, ymax, zmin, zmax) or on "
        '{"between": [[low corner], [high corner]]} in mm. inputs: a list of names under '
        "materials, which replace the parameters they set. steps: load factors that rise to 1. "
        'probes: [{"name": ..., "at": [x, y, z]}]. geometry step: {"type": "step", "file": a path '
        'in the media folder}, with mesh {"element_size": mm}.',
    }


def fem_solve(ctx: RunContext[Any], case: dict[str, Any]) -> dict[str, Any]:
    """Solve a finite element case: stress, large stretch or heat flow. Returns a job id at once;
    get the numbers and files with fem_result. The case is checked first, and an error says what to
    correct. Refine the mesh and solve again before you trust a peak stress.

    Args:
        case: The case. Start from the example that fem_equations gives for the equation.
    """
    case = {"schema": CASE, **case}
    named = case.get("equation")
    if not isinstance(named, dict) or not isinstance(named.get("id"), str):
        raise ToolFailed('the case needs "equation": {"id": ..., "version": ...}')
    # Asked with its version: of two equations with one id, only the service's own is ours.
    full = f"{named['id']}@{named.get('version')}"
    rows = media._service("equation", "list", **SERVICE)["equations"]
    allowed = [row["equation"] for row in rows if row["source"] == "built-in"]
    if full not in allowed:
        raise ToolFailed(f"{full!r} is not an equation you can use; there are {', '.join(allowed)}")
    geometry = case.get("geometry")
    if isinstance(geometry, dict) and geometry.get("type") == "step":
        file = media._source(str(geometry.get("file")), {".step", ".stp"})
        case = {**case, "geometry": {**geometry, "file": str(file)}}
    with tempfile.TemporaryDirectory(prefix="agent-rt-case-") as folder:
        data = Path(folder) / "case.json"
        data.write_text(json.dumps(case), encoding="utf-8")
        answer = media._service("run", "--case", str(data), "--key", media._key(ctx), **SERVICE)
    return {"job_id": answer["job_id"], "state": answer["state"]}


def fem_result(
    job_id: str, wait_seconds: Annotated[int, Field(ge=0, le=media.MAX_WAIT)] = 600
) -> dict[str, Any]:
    """The state of a job of fem_solve and, once it is completed, its numbers with their units for
    each load step, its probes and mesh, what the equation does not cover, and its files, now
    in the media folder: report.json with everything, and viewer.html, a 3D view for a person.
    Give a long wait_seconds rather than ask often. A failed job never goes on; its log says why.

    Args:
        job_id: As fem_solve gave it.
        wait_seconds: How long to wait for the job to finish, 1800 at most.
    """
    job, out = media._waited(job_id, wait_seconds, **SERVICE)
    if job["state"] != "completed":
        return out
    answer = media._service("job", "result", "--id", job_id, **SERVICE)
    out["files"] = media._fetched(job_id, answer["artifacts"], "fem")
    for path in out["files"]:
        if path.endswith("/report.json"):
            report = json.loads((media._root() / path).read_text(encoding="utf-8"))
            steps = report["steps"]
            out |= {
                "equation": report["equation"]["name"],
                "units": report["output_units"],
                "steps": steps[-MAX_STEPS:],
                "mesh": report["mesh"],
                "not_covered": report["equation"]["not_covered"],
            }
            if len(steps) > MAX_STEPS:
                out["steps_left_out"] = len(steps) - MAX_STEPS
    if warnings := ((answer.get("result") or {}).get("details") or {}).get("warnings"):
        out["warnings"] = warnings
    return out
