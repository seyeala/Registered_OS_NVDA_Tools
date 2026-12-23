"""Command-line client. Every command prints JSON."""

from __future__ import annotations

import json
from typing import Annotated, Any

import typer
from pydantic import BaseModel

from agent_runtime import api, config, engine
from agent_runtime.contracts import ApprovalError, ConfigError, TaskRequest

app = typer.Typer(help="Submit and manage durable agent tasks.", no_args_is_help=True)


def _emit(obj: BaseModel | dict[str, Any]) -> None:
    data = obj.model_dump(mode="json") if isinstance(obj, BaseModel) else obj
    typer.echo(json.dumps(data, indent=2))


def _message(exc: Exception) -> str:
    # str(KeyError("x")) is "'x'"; the message is the first argument.
    if isinstance(exc, KeyError) and exc.args:
        return str(exc.args[0])
    return str(exc)


def _run(fn, *args: Any, **kwargs: Any) -> None:
    eng = None
    try:
        cfg = config.load(config.config_dir())
        eng = engine.create(cfg, config.database_url())
        _emit(fn(*args, cfg=cfg, eng=eng, **kwargs))
    except (ApprovalError, ConfigError, KeyError) as exc:
        _emit({"error": _message(exc)})
        raise typer.Exit(1) from None
    except Exception as exc:  # the engine's backend: unreachable, not set up, ...
        _emit({"error": f"{type(exc).__name__}: {exc}"})
        raise typer.Exit(1) from None
    finally:
        shutdown = getattr(eng, "shutdown", None)
        if shutdown is not None:
            shutdown()


@app.command("worker")
def worker_cmd() -> None:
    """Run a worker until interrupted."""
    cfg = config.load(config.config_dir())
    eng = engine.create(cfg, config.database_url())
    engine.serve(eng, ready=lambda: typer.echo(json.dumps({"worker": "ready"}), err=True))


def _setting(text: str) -> tuple[str, Any]:
    """``name=value``, with the value read as JSON when it is JSON and as text otherwise."""
    name, sep, value = text.partition("=")
    if not sep or not name:
        raise typer.BadParameter(f"{text!r} must look like name=value", param_hint="--set")
    try:
        return name, json.loads(value)
    except ValueError:
        return name, value


@app.command()
def create(
    agent: Annotated[str, typer.Option(help="Agent id, e.g. demo.assistant")],
    input: Annotated[str, typer.Option(help="Task input text")],
    mode: Annotated[str, typer.Option(help="Mode id")] = "standard",
    key: Annotated[str | None, typer.Option(help="Idempotency key")] = None,
    settings: Annotated[
        list[str] | None,
        typer.Option(
            "--set",
            help="Mode setting for this task as name=value, e.g. review_rounds=2 or "
            "roles.reviewer.model_profile=PROVIDER/chat. Repeat for more.",
        ),
    ] = None,
) -> None:
    """Submit a task; prints its status immediately."""
    overrides = dict(_setting(text) for text in settings or [])
    request = TaskRequest(
        agent=agent, input=input, mode=mode, idempotency_key=key, overrides=overrides
    )
    _run(lambda cfg, eng: api.create(request, config=cfg, engine=eng))


@app.command()
def status(task_id: str) -> None:
    """Show a task's status."""
    _run(lambda cfg, eng: api.status(task_id, engine=eng))


@app.command()
def cancel(task_id: str) -> None:
    """Cancel a task. Takes effect at its next step boundary."""
    _run(lambda cfg, eng: api.cancel(task_id, engine=eng))


@app.command()
def result(task_id: str) -> None:
    """Show a task's result."""
    _run(lambda cfg, eng: api.result(task_id, engine=eng))


@app.command("approve")
def approve_cmd(
    task_id: str,
    approve: Annotated[
        list[str] | None, typer.Option("--approve", help="Tool call id to approve (repeatable)")
    ] = None,
    deny: Annotated[
        list[str] | None, typer.Option("--deny", help="Tool call id to deny (repeatable)")
    ] = None,
    answer: Annotated[
        str | None, typer.Option("--answer", help="Your answer to an escalation")
    ] = None,
) -> None:
    """Approve or deny the pending tool calls of a waiting task; prints its status.

    Every call listed in the task's pending_approvals must be approved or denied. A decision
    is final; the task continues once its worker picks it up. An escalation (tool name
    gate.escalate) takes an --answer: approve with one to have the output revised, without one
    to accept it; deny to fail the task.
    """
    _run(
        lambda cfg, eng: api.approve(
            task_id, approve=approve or [], deny=deny or [], answer=answer, engine=eng
        )
    )


if __name__ == "__main__":
    app()
