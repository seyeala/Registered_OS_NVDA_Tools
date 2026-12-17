"""WP12, ADR-0004: a mode may be set to ``enabled`` only with a recorded evaluation run.

A record is ``docs/eval/<id>@<version>.md``, written by ``scripts/eval_modes.py --records``.
It must come from real models: a run on simulated models (Pydantic AI's TestModel or
FunctionModel) proves the harness, not the mode. At least one of its runs must have
completed: a record of nothing but failures (a bad key, say) says nothing about the mode.

``standard@1`` was enabled before this rule, as the day-one mode. Until the owner records a
run of it on a real provider, its record is an offline run, allowed by name below. Once its
record is on real models, the name must leave the list, so that a later offline run cannot
replace that record unnoticed.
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
_COMPLETED = re.compile(r"^(\d+)/(\d+)$")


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
    """Every enabled mode needs a record of its own, made on real models only, in which at
    least one run completed. A mode in ``simulated_allowed`` may have an offline record, and
    must leave that list once its record is on real models."""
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
        elif simulated == "none" and label in simulated_allowed:
            errors.append(
                f"{path.name} is a run on real models: remove {label!r} from the modes "
                "allowed an offline record (SIMULATED_RECORD_ALLOWED)"
            )
        completed = _COMPLETED.match(fields.get("Completed runs", ""))
        if completed is None:
            errors.append(f"{path.name} does not say how many of its runs completed")
        elif int(completed[1]) == 0:
            errors.append(
                f"mode {label!r} is enabled on a record in which no run completed "
                f"({completed[0]})"
            )
    return errors


def test_every_enabled_mode_has_a_recorded_run(sample_config: RuntimeConfig) -> None:
    assert enabling_errors(sample_config, RECORDS, SIMULATED_RECORD_ALLOWED) == []


def test_allowed_offline_records_name_enabled_modes(sample_config: RuntimeConfig) -> None:
    enabled = {label for label, mode in sample_config.modes.items() if mode.status == "enabled"}
    assert SIMULATED_RECORD_ALLOWED <= enabled


def _record(label: str, simulated: str, completed: str | None = "5/5") -> str:
    text = f"# Evaluation record: {label}\n\n- Mode: {label}\n- Simulated models: {simulated}\n"
    return text if completed is None else text + f"- Completed runs: {completed}\n"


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
        (_record("pro@1", "none", "0/5"), "no run completed (0/5)"),
        (_record("pro@1", "none", None), "does not say how many of its runs completed"),
    ],
    ids=["missing", "simulated", "mixed", "unreadable", "other-mode", "none-completed", "no-count"],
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


def test_an_allowed_mode_with_a_real_record_must_leave_the_list(
    sample_config: RuntimeConfig, tmp_path: Path
) -> None:
    """Else a later offline run could replace the real record without the rule noticing."""
    (tmp_path / "standard@1.md").write_text(_record("standard@1", "none"))
    assert enabling_errors(sample_config, tmp_path, frozenset({"standard@1"})) == [
        "standard@1.md is a run on real models: remove 'standard@1' from the modes "
        "allowed an offline record (SIMULATED_RECORD_ALLOWED)"
    ]
    assert enabling_errors(sample_config, tmp_path) == []


def test_proposed_modes_need_no_record(sample_config: RuntimeConfig, tmp_path: Path) -> None:
    for mode in sample_config.modes.values():
        mode.status = "proposed"
    assert enabling_errors(sample_config, tmp_path) == []
