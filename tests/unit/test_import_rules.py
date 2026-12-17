"""Enforce the import table in docs/BUILD_PLAN.md section 4.

Two rules are checked by parsing every module under ``src/agent_runtime``:

1. Internal imports: a module may import only the internal modules listed for it.
2. External homes: ``dbos`` and ``temporalio`` only in ``engine``; provider classes only in
   ``models``; MCP classes only in ``tools``; UI libraries only in their front end.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PKG = "agent_runtime"
SRC = Path(__file__).resolve().parents[2] / "src" / PKG

# BUILD_PLAN section 4. `demo` is not in the table: it holds demo tools that are
# loaded by import path from config, so it may import nothing internal.
ALLOWED: dict[str, set[str]] = {
    "contracts": set(),
    "config": {"contracts"},
    "models": {"contracts", "config"},
    "tools": {"contracts", "config"},
    "agents": {"contracts", "models", "tools"},
    "patterns": {"contracts", "agents"},
    "modes": {"contracts", "config"},
    "engine": {"contracts", "patterns", "modes"},
    "api": {"contracts", "config", "engine", "modes"},
    # Design rule 1 lets every module import `contracts`; the table omits it for these three.
    "worker": {"contracts", "api", "config", "engine"},
    "cli": {"contracts", "api", "config", "engine"},
    "mcp_server": {"contracts", "api", "config", "engine"},
    "demo": set(),
}

# External module prefix -> internal modules allowed to import it.
EXTERNAL_HOMES: dict[str, set[str]] = {
    "dbos": {"engine"},
    "temporalio": {"engine"},
    "pydantic_ai.models": {"models"},
    "pydantic_ai.providers": {"models"},
    "pydantic_ai.mcp": {"tools"},
    "pydantic_ai.durable_exec": {"engine"},
    "typer": {"cli"},
    "fastmcp": {"tools", "mcp_server"},
    "mcp": {"mcp_server", "demo"},
}


def _owner(path: Path) -> str:
    rel = path.relative_to(SRC)
    return rel.parts[0].removesuffix(".py")


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    # Package that relative imports resolve against (the file's own package).
    rel_pkg = list(path.relative_to(SRC.parent).parent.parts)
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = rel_pkg[: len(rel_pkg) - (node.level - 1)]
                mod = ".".join(base + ([node.module] if node.module else []))
                if node.module is None:
                    names.extend(f"{mod}.{a.name}" for a in node.names)
                else:
                    names.append(mod)
            elif node.module:
                names.append(node.module)
                names.extend(f"{node.module}.{a.name}" for a in node.names)
    return names


def _modules() -> list[Path]:
    return sorted(p for p in SRC.rglob("*.py"))


def test_every_top_level_module_is_in_the_table() -> None:
    owners = {_owner(p) for p in _modules() if p.parent != SRC or p.name != "__init__.py"}
    assert owners <= set(ALLOWED), f"modules missing from import table: {owners - set(ALLOWED)}"


@pytest.mark.parametrize("path", _modules(), ids=lambda p: str(p.relative_to(SRC)))
def test_internal_imports(path: Path) -> None:
    if path.parent == SRC and path.name == "__init__.py":
        return
    owner = _owner(path)
    bad = set()
    for name in _imports(path):
        parts = name.split(".")
        if parts[0] != PKG or len(parts) < 2:
            continue
        target = parts[1]
        if target != owner and target not in ALLOWED[owner]:
            bad.add(target)
    assert not bad, f"{owner} may not import {sorted(bad)}"


@pytest.mark.parametrize("path", _modules(), ids=lambda p: str(p.relative_to(SRC)))
def test_external_homes(path: Path) -> None:
    owner = _owner(path)
    bad = set()
    for name in _imports(path):
        for prefix, homes in EXTERNAL_HOMES.items():
            if (name == prefix or name.startswith(prefix + ".")) and owner not in homes:
                bad.add(prefix)
    assert not bad, f"{owner} may not import {sorted(bad)}"


def test_checker_catches_a_violation() -> None:
    """The parser must see a forbidden import, or the rules above prove nothing."""
    fake = SRC / "contracts" / "_probe_violation.py"
    fake.write_text("from agent_runtime.engine import x\nimport dbos\n")
    try:
        names = _imports(fake)
    finally:
        fake.unlink()
    assert "agent_runtime.engine" in names
    assert "dbos" in names
