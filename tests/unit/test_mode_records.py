"""WP12, ADR-0004: a mode may be set to ``enabled`` only with a recorded evaluation run.

A record is ``docs/eval/<id>@<version>.md``, written by ``scripts/eval_modes.py --records``.
It must come from real models: a run on simulated models (Pydantic AI's TestModel or
FunctionModel) proves the harness, not the mode.

``standard@1`` was enabled before this rule, as the day-one mode. Until the owner records a
run of it on a real provider, its record is an offline run, allowed by name below.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from agent_runtime.contracts import ModeDef, RuntimeConfig

RECORDS = Path(__file__).resolve().parents[2] / "docs" / "eval"

# Enabled before ADR-0004. Remove an entry once its record comes from real models.
SIMULATED_RECORD_ALLOWED = frozenset({"standard@1"})

_FIELD = re.compile(r"^- ([^:]+): (.*)$")


def record_fields(text: str) -> dict[str, str]:
    """The ``- Key: value`` lines of a record (the first of each key)."""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if match := _FIELD.match(line):
            fields.setdefault(match[1], match[2].strip())
    return fields


def enabling_errors(
    cfg: RuntimeConfig, records: Path, simulated_allowed: frozenset[str] = frozenset()
) -> list[str]:
    """Every enabled mode needs a record of its own made on real models only."""
    errors: list[str] = []
    for label, mode in sorted(cfg.modes.items()):
        if mode.status != "enabled":
            continue
        path = records / f"{label}.md"
        if not path.is_file():
            errors.append(
                f"mode {label!r} is enabled but has no recorded run ({path.name}); "
                "run scripts/eval_modes.py --records docs/eval"
            )
            continue
        fields = record_fields(path.read_text())
        if fields.get("Mode") != label:
            errors.append(f"{path.name} records mode {fields.get('Mode')!r}, not {label!r}")
        simulated = fields.get("Simulated models")
        if simulated not in ("none", "some", "all"):
            errors.append(f"{path.name} does not say whether its models were simulated")
        elif simulated != "none" and label not in simulated_allowed:
            errors.append(
                f"mode {label!r} is enabled on a run with {simulated} models simulated; "
                "enabling needs a recorded run on real models"
            )
    return errors


def test_every_enabled_mode_has_a_recorded_run(sample_config: RuntimeConfig) -> None:
    assert enabling_errors(sample_config, RECORDS, SIMULATED_RECORD_ALLOWED) == []


def test_allowed_offline_records_name_known_modes(sample_config: RuntimeConfig) -> None:
    assert SIMULATED_RECORD_ALLOWED <= set(sample_config.modes)


def _record(label: str, simulated: str) -> str:
    return f"# Evaluation record: {label}\n\n- Mode: {label}\n- Simulated models: {simulated}\n"


def _enable(cfg: RuntimeConfig, label: str) -> RuntimeConfig:
    mode = cfg.modes[label]
    cfg.modes[label] = ModeDef.model_validate({**mode.model_dump(), "status": "enabled"})
    return cfg


@pytest.mark.parametrize(
    "record,message",
    [
        (None, "has no recorded run"),
        (_record("pro@1", "all"), "all models simulated"),
        (_record("pro@1", "some"), "some models simulated"),
        (_record("pro@1", "maybe"), "does not say whether"),
        (_record("standard@1", "none"), "records mode 'standard@1', not 'pro@1'"),
    ],
    ids=["missing", "simulated", "mixed", "unreadable", "other-mode"],
)
def test_the_rule_rejects(
    sample_config: RuntimeConfig, tmp_path: Path, record: str | None, message: str
) -> None:
    cfg = _enable(sample_config, "pro@1")
    if record is not None:
        (tmp_path / "pro@1.md").write_text(record)
    (tmp_path / "standard@1.md").write_text(_record("standard@1", "none"))
    errors = enabling_errors(cfg, tmp_path)
    assert len(errors) == 1 and message in errors[0], errors


def test_the_rule_accepts_a_run_on_real_models(
    sample_config: RuntimeConfig, tmp_path: Path
) -> None:
    cfg = _enable(sample_config, "pro@1")
    (tmp_path / "pro@1.md").write_text(_record("pro@1", "none"))
    (tmp_path / "standard@1.md").write_text(_record("standard@1", "all"))
    assert enabling_errors(cfg, tmp_path, frozenset({"standard@1"})) == []
    assert enabling_errors(cfg, tmp_path) == [
        "mode 'standard@1' is enabled on a run with all models simulated; "
        "enabling needs a recorded run on real models"
    ]


def test_proposed_modes_need_no_record(sample_config: RuntimeConfig, tmp_path: Path) -> None:
    for mode in sample_config.modes.values():
        mode.status = "proposed"
    assert enabling_errors(sample_config, tmp_path) == []
