"""Shared test helpers."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_runtime import config
from agent_runtime.contracts import ResolvedRun, RuntimeConfig, TaskResult, TaskStatus

# Tests run offline: stop Pydantic AI's release check. Worker subprocesses inherit this.
os.environ["PYDANTIC_AI_NO_VERSION_CHECK"] = "1"

SAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config"


class FakeEngine:
    """A TaskEngine with no durability, for building agents in unit tests."""

    def __init__(self) -> None:
        self.checkpointed: list[str] = []

    def start(self) -> None: ...
    def submit(self, run: ResolvedRun, task_id: str) -> str:
        return task_id
    def status(self, task_id: str) -> TaskStatus:
        raise NotImplementedError
    def cancel(self, task_id: str) -> None: ...
    def result(self, task_id: str) -> TaskResult:
        raise NotImplementedError
    def durability_capabilities(self) -> list[Any]:
        return []
    def checkpoint(self, fn: Callable) -> Callable:
        self.checkpointed.append(fn.__name__)
        return fn


@pytest.fixture
def sample_config() -> RuntimeConfig:
    return config.load(SAMPLE_CONFIG)


@pytest.fixture
def fake_engine() -> FakeEngine:
    return FakeEngine()
