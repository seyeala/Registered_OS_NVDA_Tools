"""Skills: folders of instructions an agent can read when it needs them (ADR-0012).

An agent's instructions list its skills by id and description; the ``read_skill`` tool returns
``SKILL.md`` or another text file of a skill's folder. A skill grants no permission: nothing in
it runs, and a tool it mentions must be in the agent's ``tools``.

Files are read when the tool is called and are never written. A path is confined to the skill's
folder, symbolic links included. A bad request returns a message that starts with ``error:``,
so a wrong file name does not end the run.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from agent_runtime.contracts import SkillDef

__all__ = ["MAX_CHARS", "SKILL_FILE", "instructions", "make_reader"]

SKILL_FILE = "SKILL.md"
MAX_CHARS = 20000  # characters one call returns


def instructions(skills: Mapping[str, SkillDef]) -> str:
    """What an agent is told about its skills."""
    listed = "\n".join(f"- {skill.id}: {skill.description}" for skill in skills.values())
    return (
        "You have the skills below. When one fits the task, read it with read_skill before you "
        f"start, and follow it.\n{listed}"
    )


def make_reader(skills: Mapping[str, SkillDef]) -> Callable[..., str]:
    """The ``read_skill`` tool for these skills."""

    def read_skill(skill: str, file: str = SKILL_FILE, offset: int = 0) -> str:
        """Read a file of one of your skills.

        Args:
            skill: The skill's id.
            file: A file in the skill's folder; its instructions by default.
            offset: The character to start at, to read on in a long file.
        """
        found = skills.get(skill)
        if found is None:
            return f"error: no skill {skill!r}; your skills: {sorted(skills)}"
        root = Path(found.path).resolve()
        try:
            path = (root / file).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                return f"error: skill {skill!r} has no file {file!r}; its files: {_files(root)}"
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
            return f"error: file {file!r} of skill {skill!r} cannot be read as text"
        start = max(offset, 0)
        part = text[start : start + MAX_CHARS]
        left = len(text) - start - len(part)
        return f"{part}\n[{left} more characters; offset={start + MAX_CHARS}]" if left > 0 else part

    return read_skill


def _files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
