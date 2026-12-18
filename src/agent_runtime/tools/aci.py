"""Agent-computer interface tools: tool kind ``aci`` (ADR-0011 layer 3, WP20).

Small, concise tools over the files under one root directory, after SWE-agent's ACI: a
numbered ``read``, a ``search``, and two edits that change only what they name: a range of
lines (``edit_range``) or one JSON value (``edit_json``, by RFC 6901 pointer). An entry's
``target`` names the operation; its ``aci`` settings give the root and the check:

- ``root_env``: the env var holding the root directory. It is read when the tool is called.
  Every path is relative to the root, and a path that resolves outside it (``..``, an absolute
  path, a symlink) is refused.
- ``check``: a command (argv) run in the root after each edit, ``{path}`` replaced by the edited
  file's path. Its exit code and the end of its output are returned with the edit; a failing
  check does not undo the edit.
- ``max_lines`` and ``max_matches``: how much one ``read`` or ``search`` returns.

Edits are checkpointed (their entries have ``effects: write``) and idempotent: each one is
recorded in ``<root>/.aci-journal`` under its run id and tool call id, with the file's digest
before and after, so an edit whose step runs again after a crash is not applied twice. The
journal directory is not reachable through the tools.

Edits rewrite the file atomically (a temporary file renamed over it) and keep every byte they
do not change: line endings, indentation, key order and formatting elsewhere in the file. Edits
of one file in one process run one at a time (parallel tool calls of one model turn included);
edits from two worker processes are not serialised.

Limits: ``search`` skips files over 4 MiB, matches only the first 4000 characters of a line and
has no time limit for a regular expression. ``edit_json``'s ``value`` parameter has no JSON
schema ``type`` (any JSON value), which providers' strict tool-schema modes may refuse.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic_ai import RunContext, ToolFailed

from agent_runtime.contracts import AciSettings, ConfigError, ToolEntry
from agent_runtime.tools.nvidia_retrieval import tool_name

__all__ = ["JOURNAL_DIR", "OPERATIONS", "make_tool"]

JOURNAL_DIR = ".aci-journal"
READ_OPS = ("read", "search")
WRITE_OPS = ("edit_range", "edit_json")
OPERATIONS = READ_OPS + WRITE_OPS
LINE_CHARS = 500  # a longer line is cut in read and search output
CHECK_OUTPUT_CHARS = 4000  # the end of a check's output that is returned
MAX_CONTEXT = 5
SKIP_DIRS = {".git", JOURNAL_DIR}
MAX_SEARCH_FILE = 4 * 1024 * 1024  # search skips larger files
MAX_SEARCH_LINE = 4000  # search matches the first this many characters of a line

# One lock per edited file in this process, so concurrent edits of one file (parallel tool
# calls in one model turn) apply one after the other instead of losing an update.
_locks: dict[Path, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(full: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(full, threading.Lock())


def make_tool(entry: ToolEntry) -> Callable[..., Any]:
    """The tool function of an ``aci`` entry. Raises ``ConfigError`` for a bad entry."""
    op = entry.target
    if op not in OPERATIONS:
        raise ConfigError(
            f"aci tool {entry.id!r}: target must be one of {', '.join(OPERATIONS)}, not {op!r}"
        )
    if entry.aci is None:
        raise ConfigError(f"aci tool {entry.id!r} needs aci settings (at least root_env)")
    expected = "read" if op in READ_OPS else "write"
    if entry.effects != expected:
        raise ConfigError(f"aci tool {entry.id!r}: {op} has effects {expected!r}")
    settings = entry.aci
    fn = _MAKERS[op](entry, settings)
    fn.__name__ = tool_name(entry.id)  # the tool name the model sees
    return fn


# -- paths -------------------------------------------------------------------------------


def _root(entry: ToolEntry, settings: AciSettings) -> Path:
    value = os.environ.get(settings.root_env)
    if not value:
        raise ToolFailed(f"{entry.id}: ${settings.root_env} (the tool's root) is not set")
    root = Path(value).resolve()
    if not root.is_dir():
        raise ToolFailed(f"{entry.id}: the root ${settings.root_env} is not a directory")
    return root


def _resolve(root: Path, path: str) -> Path:
    """``path`` under ``root``; refuses one that resolves outside it, or into the journal."""
    full = (root / path).resolve()
    if not full.is_relative_to(root):
        raise ToolFailed(f"{path!r} is outside the root; give a path relative to it")
    if [p.casefold() for p in full.relative_to(root).parts[:1]] == [JOURNAL_DIR]:
        raise ToolFailed(f"{path!r} is not available to this tool")
    return full


def _rel(root: Path, full: Path) -> str:
    return full.relative_to(root).as_posix() or "."


def _read_text(full: Path, path: str) -> str:
    if not full.is_file():
        raise ToolFailed(f"{path!r} is not a file")
    try:
        return full.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ToolFailed(f"{path!r} is not UTF-8 text") from exc


def _lines(text: str) -> list[str]:
    """The lines of ``text``, each with its ``\\n`` (only ``\\n`` splits lines)."""
    parts = text.split("\n")
    lines = [p + "\n" for p in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def _show(line: str) -> str:
    line = line.rstrip("\r\n")
    if len(line) > LINE_CHARS:
        return f"{line[:LINE_CHARS]}...[{len(line) - LINE_CHARS} more characters]"
    return line


def _numbered(lines: list[str], first: int, last: int) -> list[str]:
    """Lines ``first``..``last`` (1-based, inclusive) as ``  12| text``."""
    width = len(str(max(last, 1)))
    return [f"{n:>{width}}| {_show(lines[n - 1])}" for n in range(first, last + 1)]


# -- read and search ---------------------------------------------------------------------


def _make_read(entry: ToolEntry, settings: AciSettings) -> Callable[..., Any]:
    async def read(path: str, start: int = 1, count: int | None = None) -> str:
        """Show a text file's lines with their line numbers, as `  12| text`.

        Shows at most a fixed number of lines per call; the first line of the result says
        which lines are shown out of how many, so read on from where it stopped. Use the
        numbers with edit_range.

        Args:
            path: The file, relative to the root.
            start: The first line to show (1-based).
            count: How many lines to show; the default and the limit is the tool's maximum.
        """
        return await asyncio.to_thread(_read, entry, settings, path, start, count)

    return read


def _read(
    entry: ToolEntry, settings: AciSettings, path: str, start: int, count: int | None
) -> str:
    root = _root(entry, settings)
    full = _resolve(root, path)
    lines = _lines(_strip_bom(_read_text(full, path))[1])
    total = len(lines)
    if total == 0:
        return f"{_rel(root, full)}: empty file"
    if start < 1 or start > total:
        raise ToolFailed(f"start must be between 1 and {total}, the file's line count")
    count = settings.max_lines if count is None else min(count, settings.max_lines)
    if count < 1:
        raise ToolFailed("count must be at least 1")
    last = min(total, start + count - 1)
    head = f"{_rel(root, full)}: lines {start}-{last} of {total}"
    if last < total:
        head += f" (read on with start={last + 1})"
    return "\n".join([head, *_numbered(lines, start, last)])


def _make_search(entry: ToolEntry, settings: AciSettings) -> Callable[..., Any]:
    async def search(path: str, pattern: str, regex: bool = False, context: int = 0) -> str:
        """Find the lines that contain a text or match a regular expression.

        Searches one file, or every text file under a directory. Each match is shown as
        `file:12: text`, and each context line as `file-11- text`.

        Args:
            path: A file or directory, relative to the root ("." for the whole root).
            pattern: The text to find, or a Python regular expression if regex is true.
            regex: Whether pattern is a regular expression.
            context: How many lines to show before and after each match (at most 5).
        """
        return await asyncio.to_thread(_search, entry, settings, path, pattern, regex, context)

    return search


def _search(
    entry: ToolEntry, settings: AciSettings, path: str, pattern: str, regex: bool, context: int
) -> str:
    root = _root(entry, settings)
    full = _resolve(root, path)
    if regex:
        try:
            compiled = re.compile(pattern)
        except re.error as exc:
            raise ToolFailed(f"invalid regular expression {pattern!r}: {exc}") from exc
        matches: Callable[[str], bool] = lambda line: compiled.search(line) is not None  # noqa: E731
    else:
        if not pattern:
            raise ToolFailed("pattern is empty")
        matches = lambda line: pattern in line  # noqa: E731
    context = max(0, min(context, MAX_CONTEXT))
    if full.is_dir():
        files = _walk(full)
    elif full.is_file():
        files = [full]
    else:
        raise ToolFailed(f"{path!r} does not exist")
    out: list[str] = []
    found = 0
    for file in files:
        text = _text_or_none(file)
        if text is None:
            continue
        lines = _lines(_strip_bom(text)[1])
        hits = [
            i for i, line in enumerate(lines) if matches(line.rstrip("\r\n")[:MAX_SEARCH_LINE])
        ]
        if not hits:
            continue
        rel = _rel(root, file)
        shown = -1
        for i in hits:
            if found == settings.max_matches:
                out.append(f"[stopped after {found} matches; narrow the search]")
                return "\n".join(out)
            found += 1
            first = max(0, i - context)
            # Like grep: with context, "--" separates groups that do not touch.
            if context and out and (shown < 0 or first > shown + 1):
                out.append("--")
            for j in range(max(first, shown + 1), min(len(lines), i + context + 1)):
                sep = ":" if j == i or j in hits else "-"
                out.append(f"{rel}{sep}{j + 1}{sep} {_show(lines[j])}")
                shown = j
    return "\n".join(out) if out else f"no matches for {pattern!r}"


def _walk(top: Path) -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        files.extend(Path(dirpath) / name for name in sorted(filenames))
    return files


def _text_or_none(file: Path) -> str | None:
    """The file's text, or ``None`` for a binary or non-UTF-8 file, or one that is a link out
    of the tree (``os.walk`` lists links without following them)."""
    if file.is_symlink() or not file.is_file():
        return None
    try:
        if file.stat().st_size > MAX_SEARCH_FILE:
            return None
        data = file.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


# -- edits -------------------------------------------------------------------------------


def _make_edit_range(entry: ToolEntry, settings: AciSettings) -> Callable[..., Any]:
    async def edit_range(ctx: RunContext[Any], path: str, start: int, end: int, text: str) -> str:
        """Replace lines start..end of a text file (1-based, inclusive) with text.

        Use the line numbers read shows. To insert without replacing, give end = start - 1
        (the text goes before line start; start = line count + 1 appends). An empty text
        deletes the lines. Returns the edited lines with their new numbers, and the result
        of the file check if one is configured.

        Args:
            path: The file, relative to the root.
            start: The first line to replace.
            end: The last line to replace, or start - 1 to insert.
            text: The new lines.
        """

        def change(old: str, rel: str) -> tuple[str, str]:
            bom, old = _strip_bom(old)
            lines = _lines(old)
            total = len(lines)
            if not 1 <= start <= total + 1:
                raise ToolFailed(f"start must be between 1 and {total + 1}")
            if not start - 1 <= end <= total:
                raise ToolFailed(f"end must be between start - 1 ({start - 1}) and {total}")
            eol = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
            new = _lines(text.replace("\r\n", "\n").replace("\n", eol))
            last_open = end == total and total > 0 and not lines[-1].endswith("\n")
            if new and not new[-1].endswith("\n") and not last_open and total > 0:
                new[-1] += eol
            if start > total and total > 0 and not lines[-1].endswith("\n") and new:
                lines[-1] += eol  # appending after a last line with no line break
            result = lines[: start - 1] + new + lines[end:]
            shown_first = max(1, start - 2)
            shown_last = min(len(result), start + len(new) + 1)
            done = (
                f"edited {rel}: lines {start}-{end} replaced by {len(new)} lines "
                f"(now {len(result)} lines)"
            )
            if shown_last >= shown_first:
                view = _numbered(result, shown_first, shown_last)[: settings.max_lines]
                done = "\n".join([done, *view])
            return bom + "".join(result), done

        return await _edit(entry, settings, ctx, path, change)

    return edit_range


def _make_edit_json(entry: ToolEntry, settings: AciSettings) -> Callable[..., Any]:
    async def edit_json(ctx: RunContext[Any], path: str, pointer: str, value: Any) -> str:
        """Set one value in a JSON file, changing only that value's text.

        pointer is an RFC 6901 JSON pointer: "/a/b/0" is index 0 of key "b" of key "a"
        ("~1" stands for "/" and "~0" for "~" in a key). An existing value is replaced; a
        missing last key is added to its object; "-" as the last token appends to an
        array. Returns what changed, and the result of the file check if one is configured.

        Args:
            path: The JSON file, relative to the root.
            pointer: Where to set the value.
            value: The new value (any JSON value).
        """

        def change(old: str, rel: str) -> tuple[str, str]:
            new, what = json_set(old, pointer, value)
            return new, f"edited {rel}: {what}"

        return await _edit(entry, settings, ctx, path, change)

    return edit_json


async def _edit(
    entry: ToolEntry,
    settings: AciSettings,
    ctx: RunContext[Any],
    path: str,
    change: Callable[[str, str], tuple[str, str]],
) -> str:
    root = _root(entry, settings)
    full = _resolve(root, path)
    rel = _rel(root, full)
    key = None
    if ctx.run_id and ctx.tool_call_id:
        key = hashlib.sha256(f"{entry.id}\0{ctx.run_id}\0{ctx.tool_call_id}".encode()).hexdigest()
    done = await asyncio.to_thread(_apply, root, full, rel, key, change)
    if settings.check:
        done += "\n" + await _check(root, rel, settings.check, entry.timeout_seconds)
    return done


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _apply(
    root: Path,
    full: Path,
    rel: str,
    key: str | None,
    change: Callable[[str, str], tuple[str, str]],
) -> str:
    """Apply ``change`` once per ``key``: an edit that was already applied is not repeated."""
    with _lock(full):
        try:
            return _apply_locked(root, full, rel, key, change)
        except OSError as exc:
            raise ToolFailed(f"cannot edit {rel!r}: {exc.strerror or exc}") from exc


def _apply_locked(
    root: Path,
    full: Path,
    rel: str,
    key: str | None,
    change: Callable[[str, str], tuple[str, str]],
) -> str:
    record = _journal(root) / f"{key}.json" if key else None
    current = _read_text(full, rel).encode("utf-8")
    if record is not None and record.exists():
        entry = json.loads(record.read_text(encoding="utf-8"))
        if entry["path"] != rel:
            raise ToolFailed(f"this tool call already edited {entry['path']!r}")
        if _digest(current) == entry["after"]:
            return entry["result"]  # applied before the step was recorded
        if _digest(current) != entry["before"]:
            raise ToolFailed(f"{rel!r} changed since this edit was first tried; read it again")
    new_text, result = change(current.decode("utf-8"), rel)
    new = new_text.encode("utf-8")
    if record is not None:
        record.parent.mkdir(exist_ok=True)
        if record.parent.is_symlink() or not record.parent.is_dir():
            raise ToolFailed(f"{JOURNAL_DIR} under the root is not a directory; edits are off")
        journal = {"path": rel, "before": _digest(current), "after": _digest(new), "result": result}
        _write_atomic(record, json.dumps(journal).encode("utf-8"))
    if new != current:
        _write_atomic(full, new)
    return result


def _journal(root: Path) -> Path:
    """The journal directory; refused if it is a link (it could point outside the root)."""
    journal = root / JOURNAL_DIR
    if journal.is_symlink() or (journal.exists() and not journal.is_dir()):
        raise ToolFailed(f"{JOURNAL_DIR} under the root is not a directory; edits are off")
    return journal


def _strip_bom(text: str) -> tuple[str, str]:
    """``text``'s byte-order mark (or ``""``) and the rest, so edits keep the mark."""
    return ("\ufeff", text[1:]) if text.startswith("\ufeff") else ("", text)


def _write_atomic(target: Path, data: bytes) -> None:
    """Write ``data`` to a temporary file beside ``target`` and rename it over ``target``."""
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if target.exists():
            os.chmod(tmp, target.stat().st_mode & 0o7777)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


async def _check(root: Path, rel: str, command: list[str], timeout: float) -> str:
    argv = [part.replace("{path}", rel) for part in command]
    shown = " ".join(argv)
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=root,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except OSError as exc:
        return f"check `{shown}` could not start: {exc}"
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return f"check `{shown}` timed out after {timeout:g} s"
    text = output.decode("utf-8", errors="replace").strip()
    if len(text) > CHECK_OUTPUT_CHARS:
        cut = len(text) - CHECK_OUTPUT_CHARS
        text = f"...[{cut} characters cut]\n" + text[-CHECK_OUTPUT_CHARS:]
    verdict = "passed" if proc.returncode == 0 else f"FAILED (exit {proc.returncode})"
    return f"check `{shown}` {verdict}" + (f":\n{text}" if text else "")


# -- JSON pointer edits ------------------------------------------------------------------

_DECODER = json.JSONDecoder()
_WS = " \t\n\r"


def _skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i] in _WS:
        i += 1
    return i


class _Member:
    """One member of an object or array: its key (or index) and the spans of its text."""

    __slots__ = ("key", "key_start", "key_end", "start", "end")

    def __init__(self, key: Any, key_start: int, key_end: int, start: int, end: int) -> None:
        self.key, self.key_start, self.key_end = key, key_start, key_end
        self.start, self.end = start, end


def _members(text: str, start: int) -> list[_Member]:
    """The members of the object or array whose ``{`` or ``[`` is at ``start``.

    ``text`` must be valid JSON (``json.loads`` accepted it)."""
    is_object = text[start] == "{"
    close = "}" if is_object else "]"
    members: list[_Member] = []
    i = _skip_ws(text, start + 1)
    if text[i] == close:
        return members
    while True:
        key: Any = len(members)
        key_start = key_end = i
        if is_object:
            key, key_end = _DECODER.raw_decode(text, i)
            i = _skip_ws(text, key_end)
            i = _skip_ws(text, i + 1)  # past ':'
        _, end = _DECODER.raw_decode(text, i)
        members.append(_Member(key, key_start, key_end, i, end))
        i = _skip_ws(text, end)
        if text[i] != ",":
            return members
        i = _skip_ws(text, i + 1)


def _tokens(pointer: str) -> list[str]:
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise ToolFailed(f"JSON pointer {pointer!r} must be empty or start with '/'")
    tokens = pointer[1:].split("/")
    for token in tokens:
        if re.search(r"~(?![01])", token):
            raise ToolFailed(f"JSON pointer {pointer!r}: '~' must be followed by 0 or 1")
    return [t.replace("~1", "/").replace("~0", "~") for t in tokens]


def _index(token: str, pointer: str) -> int:
    if not re.fullmatch(r"0|[1-9][0-9]*", token):
        raise ToolFailed(f"JSON pointer {pointer!r}: {token!r} is not an array index")
    return int(token)


def _child(text: str, start: int, token: str, pointer: str) -> _Member | None:
    """The member ``token`` names in the container at ``start``, or ``None`` if it is missing.

    Of repeated keys, the last one counts, as for ``json.loads``."""
    if text[start] not in "{[":
        raise ToolFailed(
            f"JSON pointer {pointer!r}: {token!r} is inside a value that is not an object "
            "or array"
        )
    members = _members(text, start)
    if text[start] == "{":
        found = [m for m in members if m.key == token]
        return found[-1] if found else None
    if token == "-":
        return None
    i = _index(token, pointer)
    return members[i] if i < len(members) else None


def _dump(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except ValueError as exc:  # NaN or an infinity: not JSON
        raise ToolFailed(f"the value is not valid JSON: {exc}") from exc


def json_set(text: str, pointer: str, value: Any) -> tuple[str, str]:
    """``text`` (a JSON document) with the value at ``pointer`` set to ``value``, and a line
    saying what changed. Only that value's text changes, or, for a new member, the text
    inserted after the container's last member."""
    bom, body = _strip_bom(text)
    try:
        json.loads(body)
    except ValueError as exc:
        raise ToolFailed(f"the file is not valid JSON: {exc}") from exc
    tokens = _tokens(pointer)
    new_value = _dump(value)
    pos = _skip_ws(body, 0)
    if not tokens:
        end = _DECODER.raw_decode(body, pos)[1]
        new_body = body[:pos] + new_value + body[end:]
        what = "replaced the whole document"
    else:
        for depth, token in enumerate(tokens[:-1]):
            member = _child(body, pos, token, pointer)
            if member is None:
                missing = "/" + "/".join(tokens[: depth + 1])
                raise ToolFailed(f"JSON pointer {pointer!r}: nothing at {missing!r}")
            pos = member.start
        last = tokens[-1]
        member = _child(body, pos, last, pointer)
        if member is not None:
            new_body = body[: member.start] + new_value + body[member.end :]
            old_size = member.end - member.start
            what = f"{pointer} set ({old_size} characters replaced by {len(new_value)})"
        else:
            new_body, what = _insert(body, pos, last, new_value, pointer)
    result = bom + new_body
    _verify(new_body, tokens, value, pointer)
    return result, what


def _insert(body: str, start: int, token: str, new_value: str, pointer: str) -> tuple[str, str]:
    """Add a member to the container at ``start``, after its last member, spaced like its
    first member."""
    is_object = body[start] == "{"
    members = _members(body, start)
    if not is_object and token != "-" and _index(token, pointer) != len(members):
        raise ToolFailed(
            f"JSON pointer {pointer!r}: index {token} is past the end of the array "
            f"({len(members)} items; use '-' to append)"
        )
    if is_object:
        colon = body[members[0].key_end : members[0].start] if members else ": "
        text = _dump(token) + colon + new_value
    else:
        text = new_value
    if members:
        first = members[0]
        if len(members) > 1:  # the text between two members, minus the comma
            second = members[1]
            between = body[first.end : second.key_start if is_object else second.start]
            lead = between.replace(",", "", 1)
        else:
            lead = body[start + 1 : first.key_start if is_object else first.start] or " "
        at = members[-1].end
        insert = "," + lead + text
    else:
        at = start + 1
        insert = text
    kind = "key" if is_object else "item"
    return body[:at] + insert + body[at:], f"{pointer} added (new {kind}, {len(insert)} characters)"


def _verify(new_body: str, tokens: list[str], value: Any, pointer: str) -> None:
    """Check that the edited document parses and holds ``value`` at ``pointer``."""
    try:
        node = json.loads(new_body)
    except ValueError as exc:  # pragma: no cover - a bug in the splice, never the model's input
        raise ToolFailed(f"the edit would make the file invalid JSON: {exc}") from exc
    for token in tokens:
        node = node[-1 if token == "-" else int(token)] if isinstance(node, list) else node[token]
    if node != json.loads(_dump(value)):  # pragma: no cover - as above
        raise ToolFailed(f"the edit did not set {pointer!r} as asked; the file was not changed")


_MAKERS: dict[str, Callable[[ToolEntry, AciSettings], Callable[..., Any]]] = {
    "read": _make_read,
    "search": _make_search,
    "edit_range": _make_edit_range,
    "edit_json": _make_edit_json,
}
