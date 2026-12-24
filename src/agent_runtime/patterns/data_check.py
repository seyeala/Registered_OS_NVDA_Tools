"""The data check of pattern ``plan_cover_verify`` (mode ``ultra``, ADR-0015): when a task needs
many single values copied out of tool results, check the copies before anything is computed.

The coverage check sees that a page was opened, not whether its numbers were copied right. Here
the planner says what table the task needs, and

1. **collect**: the executor makes its lookups and hands in only the table, one row per line;
2. **read again**: the ``reader``, an agent without tools, gets the stored results one by one with
   the table's row names, not its values, and copies the values itself. It also names rows the
   table lacks;
3. **compare** is code: rows whose two readings differ, rows only one of them has, and a table
   shorter than planned;
4. **settle**: the executor gets those points by number, looks them up again and answers each.
   Once, only when there are any, and only listed rows can change.

The executor then does the task from the table, which says which rows are still open. This module
holds the parts that are code and the prompts; ``collect`` runs the steps. All of it runs in
workflow code, so it must stay deterministic and quick.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    ValidationError,
    ValidatorFunctionWrapHandler,
    WrapValidator,
)

from agent_runtime.patterns.tool_calls import Call

__all__ = [
    "Collected", "DataNeed", "MaybeNeed", "Point", "Row", "Table", "block", "collect", "parse",
    "points", "readings",
]

MAX_READS = 120  # results the reader gets, best first
SAMPLE_ROWS = 30  # of a table a program made that are read a second time
MAX_OTHER_READS = 6  # of them, beside those the executor names as its sources
TABLE_TOP_LINES = 3  # of a table that are repeated where a read starts inside it
MAX_FAILED_READS = 3  # in a row, then the second reading ends
READ_CHARS = 30_000  # of a result per read; a longer one is read in parts
MAX_POINTS = 80  # rows looked up again
MAX_EXTRA = 20  # of them, rows only the reader has
MAX_OPEN_SHOWN = 40  # open rows a later prompt lists
MAX_NOTES_CHARS = 4000  # what the executor says beside the table

Ask = Callable[[str], Awaitable[str]]
# Like Ask, but None when the request failed.
Read = Callable[[str], Awaitable[str | None]]
Key = tuple[str, ...]


def _count(value: Any) -> Any:
    """The first whole number in a text such as "about 240"."""
    found = re.search(r"\d+", value.replace(",", "")) if isinstance(value, str) else None
    return int(found[0]) if found else value


RowCount = Annotated[int, BeforeValidator(_count)]


class DataNeed(BaseModel):
    """The table of values a task needs."""

    rows_mean: str = Field(description="What one row is, and which rows the table must have")
    keys: list[str] = Field(
        description="The columns that together name one row: one column for each part of the "
        "name, such as season, race and driver, never combined",
        min_length=1,
    )
    values: list[str] = Field(description="The columns copied from the results", min_length=1)
    value_format: str = Field(
        description="How to write a value, and what to write when a row has none, such as 0"
    )
    rows: RowCount = Field(
        description="How many rows the complete table has, as well as you can tell"
    )


def _or_none(value: Any, handler: ValidatorFunctionWrapHandler) -> Any:
    try:
        return handler(value)
    except ValidationError:
        return None


# A description that is not valid counts as none: it is optional, and the plan is worth keeping.
MaybeNeed = Annotated[DataNeed | None, WrapValidator(_or_none)]


@dataclass
class Row:
    keys: Key  # as written
    values: Key


@dataclass
class Table:
    """Rows by comparable key, in the order given."""

    rows: dict[Key, Row] = field(default_factory=dict)
    conflicts: dict[Key, list[Key]] = field(default_factory=dict)  # other values given for a row
    notes: str = ""
    sources: str = ""  # the notes in full: they name the calls the rows came from


# -- cells ---------------------------------------------------------------------------------------


def _fold(text: str) -> str:
    """Text without case, accents and Markdown marks, with single spaces."""
    text = unicodedata.normalize("NFKD", re.sub(r"[*`]", "", text))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split()).casefold()


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", _fold(text)))


def _key(cells: Sequence[str]) -> Key:
    return tuple(map(_fold, cells))


def _value(text: str) -> str:
    """A value as a comparison sees it: numbers by size, any other text folded."""
    text = _fold(text)
    if re.fullmatch(r"[+-]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?", text):
        number = Decimal(text.replace(",", ""))
        return format(number.normalize(), "f") if number else "0"
    return text


def _same(left: Key, right: Key) -> bool:
    return tuple(map(_value, left)) == tuple(map(_value, right))


def _cells(line: str) -> list[str]:
    """The cells of a line with ``|`` between them, without a list mark in front."""
    line = re.sub(r"^\s*[-*+\u2022]\s+", "", line).strip().strip("`").strip()
    if "|" not in line:
        return []
    return [cell.strip() for cell in line.removeprefix("|").removesuffix("|").split("|")]


def _head(cell: str) -> str:
    """A first cell that is a number or a word, whatever stands around it: ``[12]`` is ``12``."""
    return re.sub(r"^\W+|\W+$", "", cell).casefold()


def _is_rule(cells: Sequence[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-+:?", cell) for cell in cells)


def _line(*cells: str) -> str:
    return f"| {' | '.join(cells)} |"


def _show(rows: Sequence[Row]) -> str:
    return "\n".join(_line(*row.keys, *row.values) for row in rows)


# -- the first reading ---------------------------------------------------------------------------


def parse(need: DataNeed, text: str) -> Table:
    """The table in an executor's reply: its lines with exactly one cell per column. A header and
    a Markdown rule are skipped; every other line is a note."""
    table, notes = Table(), []
    width, header = len(need.keys) + len(need.values), _key(need.keys)
    lines = text.splitlines()
    for n, line in enumerate(lines):
        cells = _cells(re.sub(r"^\s*\d+[.)]\s+(?=\|)", "", line))  # a numbered table line
        if _is_rule(cells):
            continue
        if len(cells) != width:
            # An answer given too early must not steer the work that follows.
            if line.strip().strip("`") and not re.match(r"\W*answer\W*:", line, re.IGNORECASE):
                notes.append(line.strip())
            continue
        row = Row(tuple(cells[: len(need.keys)]), tuple(cells[len(need.keys) :]))
        key = _key(row.keys)
        if key == header or (n + 1 < len(lines) and _is_rule(_cells(lines[n + 1]))):
            continue
        if key not in table.rows:
            table.rows[key] = row
        elif not _same(table.rows[key].values, row.values):
            table.conflicts.setdefault(key, []).append(row.values)
    table.sources = "\n".join(notes)
    table.notes = table.sources[:MAX_NOTES_CHARS]
    return table


# -- the second reading --------------------------------------------------------------------------


@dataclass
class Readings:
    """What the reader copied: per row its values and the call they came from, in the order
    read; and rows the table lacks. ``stopped``: some results were left unread or failed."""

    found: dict[Key, list[tuple[Key, str]]] = field(default_factory=dict)
    extra: dict[Key, tuple[Row, str]] = field(default_factory=dict)
    stopped: bool = False


@dataclass
class _Page:
    source: str
    text: str
    named: bool = False  # the executor says it copied from here


@dataclass
class _Part:
    call: Call
    number: int | None  # which part of a longer whole, when the call asks for one
    head: str  # the result's other fields
    text: str


def _part(call: Call) -> tuple[str, _Part]:
    """What a call belongs to (the same for every part of one whole) and its part of it. A call
    asks for a part when exactly one of its arguments is a whole number."""
    numbers = [n for n, v in call.args.items() if isinstance(v, int) and not isinstance(v, bool)]
    name = numbers[0] if len(numbers) == 1 else None
    rest = {key: value for key, value in call.args.items() if key != name}
    whole = json.dumps([call.tool, rest], sort_keys=True, default=str)
    head, text = "", call.text
    if not isinstance(call.content, str):  # JSON writes a line break as \\n
        text = text.replace("\\n", "\n").replace("\\t", "\t")
    if isinstance(call.content, dict):  # its long text as it is, not as JSON
        longest = max(
            (
                key for key, value in call.content.items()
                if isinstance(value, str) and value not in call.args.values()
            ),
            key=lambda key: len(call.content[key]), default=None,
        )
        # A last part may be short; any other result is taken apart only for one long text.
        if longest and (name or len(call.content[longest]) > len(call.text) / 3):
            others = {key: value for key, value in call.content.items() if key != longest}
            head, text = json.dumps(others, ensure_ascii=False, default=str), call.content[longest]
    return whole, _Part(call, call.args[name] if name else None, head, text)


def _named(call: Call, notes: Sequence[str]) -> bool:
    """Whether a line of the executor's sources names every argument of this call."""
    values = [" ".join(re.findall(r"\w+", str(value).casefold())) for value in call.args.values()]
    return any(
        all(re.search(rf"(?<!\w){re.escape(value)}(?!\w)", note) for value in values if value)
        for note in notes
    )


def _windows(text: str) -> list[str]:
    """``text`` in pieces of ``READ_CHARS``, cut at line ends. A piece that starts inside a
    Markdown table gets the table's first lines again, which name its columns."""
    lines, pieces = text.splitlines(keepends=True), []
    lines = [line[n : n + READ_CHARS] for line in lines for n in range(0, len(line), READ_CHARS)]
    piece, size, top = [], 0, 0  # top: where the table around the current line starts
    for n, line in enumerate(lines):
        if not line.startswith("|") or not lines[n - 1].startswith("|"):
            top = n
        if piece and size + len(line) > READ_CHARS:
            pieces.append("".join(piece))
            piece = lines[top : min(top + TABLE_TOP_LINES, n)]
            size = sum(map(len, piece))
        piece.append(line)
        size += len(line)
    return [*pieces, "".join(piece)] if piece else pieces


def _pages(calls: Sequence[Call], reads: set[str], sources: str = "") -> list[_Page]:
    """The results to read: each different one of a read tool once. Parts of one whole that
    follow each other are joined, because a table may run over from one to the next."""
    wholes: dict[str, list[_Part]] = {}
    seen: set[str] = set()
    for call in calls:
        if call.tool in reads and call.outcome == "success" and call.text not in seen:
            seen.add(call.text)
            whole, part = _part(call)
            wholes.setdefault(whole, []).append(part)
    notes = [" ".join(re.findall(r"\w+", line.casefold())) for line in sources.splitlines()]
    pages: list[_Page] = []
    for parts in wholes.values():
        if any(part.number is not None for part in parts):
            for part in parts:  # a call that names no part got the first
                part.number = 1 if part.number is None else part.number
        parts.sort(key=lambda part: part.number or 0)
        runs: list[list[_Part]] = []
        for part in parts:
            last = runs[-1][-1] if runs else None
            if last and None not in (last.number, part.number) and last.number + 1 == part.number:
                runs[-1].append(part)
            else:
                runs.append([part])
        for run in runs:
            source = " and ".join(f"{p.call.tool}({p.call.args_text})" for p in run)
            named = any(_named(part.call, notes) for part in run)
            head = f"{run[0].head}\n" if run[0].head else ""
            for piece in _windows("".join(part.text for part in run)):
                pages.append(_Page(source, head + piece, named))
    return pages


def _shares(page: _Page, labels: Sequence[set[str]]) -> list[float]:
    """For each row, the share of its name's words the page has; nothing below half."""
    words = _words(f"{page.source}\n{page.text}")
    shares = [len(label & words) / len(label) if label else 0 for label in labels]
    return [share if share >= 0.5 else 0 for share in shares]


def _read_prompt(
    task: str, need: DataNeed, table: Table, page: _Page, sample: bool = False
) -> str:
    labels = "\n".join(
        f"{n} | {' | '.join(row.keys)}" for n, row in enumerate(table.rows.values(), 1)
    )
    values = " | ".join(need.values)
    other = (
        "The list is a part of a longer table: leave out every other row." if sample else
        "Then check whether this result states a row that belongs in the table "
        f"({need.rows_mean}) but is not in the list. For each such row write: "
        f"NEW | {' | '.join(need.keys)} | {values}, with names spelled as in the list."
    )
    return (
        "Copy values out of one tool result. They are for the task below, which another worker "
        f"does; you only copy.\n\nTask:\n{task}\n\nRows ({need.rows_mean}), as number | "
        f"{' | '.join(need.keys)}:\n{labels}\n\n"
        f"The tool call was {page.source} and its result, or a part of it, is:\n{page.text}\n\n"
        f"Reply with lines only, following these rules:\n"
        f"1. For each row of the list that this result states, write: number | {values}\n"
        f"2. {other}\n"
        f"3. Write values like this: {need.value_format}. Count the columns of a table with "
        "care.\n"
        "4. Write nothing for a row this result does not state. Never guess and never use what "
        "you remember.\n"
        "If the result states none of the rows, reply NONE."
    )


def _take(need: DataNeed, table: Table, page: _Page, reply: str, into: Readings) -> None:
    """Add one reply to ``into``."""
    labels, width = list(table.rows), len(need.keys) + len(need.values)
    for line in reply.splitlines():
        cells = _cells(line)
        if not cells:
            continue
        head, rest = _head(cells[0]), tuple(cells[1:])
        if head.isdecimal() and 1 <= int(head) <= len(labels):
            key = labels[int(head) - 1]
            if len(rest) == width:  # it repeated the name, which says more than the number
                named, rest = _key(rest[: len(need.keys)]), rest[len(need.keys) :]
                key = named if named in table.rows else key
            if len(rest) == len(need.values) and all(rest):
                into.found.setdefault(key, []).append((rest, page.source))
        elif head == "new" and len(rest) == width and all(rest):
            row = Row(rest[: len(need.keys)], rest[len(need.keys) :])
            key = _key(row.keys)
            if key in table.rows:
                into.found.setdefault(key, []).append((row.values, page.source))
            else:
                into.extra.setdefault(key, (row, page.source))


async def readings(
    task: str, need: DataNeed, table: Table, calls: Sequence[Call], reads: set[str], read: Read,
    room: Callable[[], bool] = lambda: True, sample: bool = False,
) -> Readings:
    """Have the results read again, those that name the most unread rows first, until every row
    has a second reading or no result names an unread one. ``room`` says whether the task's
    budget allows another read. ``sample``: the table is a part of a longer one."""
    result, failed = Readings(), 0
    keys = list(table.rows)
    labels = [_words(" ".join(table.rows[key].keys)) for key in keys]
    pages = _pages(calls, reads, table.sources)
    if not any(page.named for page in pages):  # it named none, so any may be one
        for page in pages:
            page.named = True
    left, others = [(page, _shares(page, labels)) for page in pages], 0
    for done in range(MAX_READS + 1):
        unread = [n for n, key in enumerate(keys) if key not in result.found]
        scores = [
            (page.named, score) if (score := sum(shares[n] for n in unread)) else (False, 0)
            for page, shares in left
        ]
        best = max(range(len(scores)), key=scores.__getitem__, default=None)
        if best is None or not scores[best][1]:
            break
        page, _ = left[best]
        others += not page.named
        if (
            done == MAX_READS or others > MAX_OTHER_READS or failed == MAX_FAILED_READS
            or not room()
        ):
            result.stopped = True
            break
        left.pop(best)
        reply = await read(_read_prompt(task, need, table, page, sample))
        if reply is None:
            failed += 1
            result.stopped = True
            continue
        failed = 0
        _take(need, table, page, reply, result)
    return result


# -- comparing and settling ----------------------------------------------------------------------


@dataclass
class Point:
    """One row the two readings do not settle. ``seen`` holds every value read for it."""

    kind: str  # differ, extra (only the reader has it) or unread (only the table has it)
    key: Key
    keys: Key  # as written
    text: str
    seen: list[Key] = field(default_factory=list)


def points(table: Table, read: Readings) -> list[Point]:
    """The open rows, the plainest first. A row is settled when any second reading of it gave the
    table's values."""
    differ, unread = [], []
    for key, row in table.rows.items():
        second = read.found.get(key, [])
        if key not in table.conflicts and any(_same(v, row.values) for v, _ in second):
            continue
        name, own = _line(*row.keys), [row.values, *table.conflicts.get(key, [])]
        said = " and ".join(" | ".join(values) for values in own)
        if second:
            values, source = second[0]
            text = f"{name} the table says {said}; a second reading of {source} says " + (
                " | ".join(values)
            )
        elif key in table.conflicts:
            text = f"{name} the table was given with both {said}"
        else:
            why = "was not read a second time" if read.stopped else (
                "was not found by a second reading of the results"
            )
            unread.append(Point("unread", key, row.keys, f"{name} says {said} and {why}", own))
            continue
        differ.append(Point("differ", key, row.keys, text, [*own, *(v for v, _ in second)]))
    extra = [
        Point(
            "extra", key, row.keys,
            f"{_line(*row.keys)} is not in the table; a second reading of {source} says "
            f"{' | '.join(row.values)}",
            [row.values],
        )
        for key, (row, source) in read.extra.items()
    ]
    return differ + extra[:MAX_EXTRA] + unread


def _settle_prompt(
    task: str, need: DataNeed, table: Table, listed: Sequence[Point], short: bool
) -> str:
    values = " | ".join(need.values)
    asked = "\n".join(f"{n}. {point.text}" for n, point in enumerate(listed, 1))
    missing = ""
    if short:
        missing = (
            f"The table has {len(table.rows)} rows; about {need.rows} were expected. Look for the "
            f"missing ones. For each you find write: NEW | {' | '.join(need.keys)} | {values}, "
            "with names spelled as in the table. Rows the worker left out on purpose, because "
            "they count for nothing, are not missing.\n"
        )
    notes = f"The worker's notes:\n{table.notes}\n\n" if table.notes else ""
    return (
        "A worker collected data for the task below, and its values were read a second time from "
        f"the same tool results. Do not do the task; settle the open points.\n\nTask:\n{task}\n\n"
        f"The table ({need.rows_mean}; values: {need.value_format}):\n"
        f"{_line(*need.keys, *need.values)}\n{_show(list(table.rows.values()))}\n\n{notes}"
        f"Open points:\n{asked or '(none)'}\n\n"
        "For each point make the tool call that shows the row, look, and decide what the source "
        "says. Either reading may be wrong. Then reply with one line for each point, by its "
        f"number, also when the table is right:\n"
        f"number | {values}\n"
        "or, when the table should not have the row, or has it already under another name:\n"
        f"number | REMOVE\n{missing}Leave out a point you could not settle."
    )


def _settle(
    need: DataNeed, table: Table, listed: Sequence[Point], reply: str
) -> list[str]:
    """Apply the answers to ``table``. Returns what stays open, one line each."""
    answers: dict[int, list[Key | None]] = {}  # None: remove
    numbers = {point.key: n for n, point in enumerate(listed, 1)}
    width, new = len(need.keys) + len(need.values), []
    for line in reply.splitlines():
        cells = _cells(line)
        if len(cells) < 2:
            continue
        head, rest = _head(cells[0]), tuple(cells[1:])
        if head.isdecimal() and 1 <= int(head) <= len(listed) and len(cells) != width:
            n = int(head)
        elif head == "new" and len(rest) == width and all(rest):
            new.append(Row(rest[: len(need.keys)], rest[len(need.keys) :]))
            continue
        elif len(cells) == width and _key(cells[: len(need.keys)]) in numbers:
            n, rest = numbers[_key(cells[: len(need.keys)])], tuple(cells[len(need.keys) :])
        elif head.isdecimal() and 1 <= int(head) <= len(listed):
            n = int(head)
        else:
            continue
        if len(rest) == width:
            rest = rest[len(need.keys) :]
        if _head(rest[-1]) == "remove":
            answers.setdefault(n, []).append(None)
        elif len(rest) == len(need.values) and all(rest):
            answers.setdefault(n, []).append(rest)

    still = []
    for n, point in enumerate(listed, 1):
        given = answers.get(n, [])
        if not given or any(
            (a is None) != (given[0] is None) or (a and given[0] and not _same(a, given[0]))
            for a in given
        ):
            still.append(point.text)
            continue
        if given[0] is None:
            table.rows.pop(point.key, None)
            continue
        table.rows[point.key] = Row(point.keys, given[0])
        if point.kind != "unread" and not any(_same(given[0], seen) for seen in point.seen):
            still.append(f"{point.text}; looked up again it was {' | '.join(given[0])}")
    names = {tuple(sorted(_words(" ".join(row.keys)))) for row in table.rows.values()}
    for row in new:
        name = tuple(sorted(_words(" ".join(row.keys))))
        if name not in names:
            names.add(name)
            table.rows[_key(row.keys)] = row
            still.append(f"{_line(*row.keys, *row.values)} was found late and read only once")
    return still


# -- the steps -----------------------------------------------------------------------------------


@dataclass
class Collected:
    """``table`` is ``None`` when the executor gave none; ``reply`` is its reply; ``open`` says
    which rows were not settled; ``program`` is the call that printed the table, if one did."""

    table: Table | None
    reply: str
    open: list[str] = field(default_factory=list)
    program: Call | None = None


def _form(need: DataNeed) -> str:
    return (
        f"Reply with one line per row, every row written out, also those whose value counts for "
        f"nothing:\n{_line(*need.keys, *need.values)}\nValues: {need.value_format}."
    )


FROM_PROGRAM = "TABLE FROM PROGRAM"


def _program_rule(need: DataNeed) -> str:
    return (
        "When a program can take these rows out of the results, let it do so instead of typing "
        "them: it prints one line for each row, in the form above and with nothing else on the "
        f"line, and checks that no row is missing. Then write {FROM_PROGRAM} in place of the "
        "rows: the lines your last program printed are the table."
    )


def _printed(
    need: DataNeed, calls: Sequence[Call], runs: Collection[str]
) -> tuple[Table, Call] | None:
    """The table the last program that succeeded printed, with its call. A long output that was
    cut is no table."""
    for call in reversed(calls):
        if call.tool not in runs or call.outcome != "success" or not isinstance(call.content, dict):
            continue
        out = call.content.get("stdout")
        if call.content.get("exit_code") != 0 or not isinstance(out, str) or "[output cut" in out:
            return None
        table = parse(need, out)
        return (table, call) if table.rows else None
    return None


def _with_typed(table: Table, typed: Table) -> Table:
    """The table a program printed, with the notes and rows the executor typed beside it."""
    table.notes, table.sources = typed.notes, typed.sources
    for key, row in typed.rows.items():
        if key not in table.rows:
            table.rows[key] = row
        elif not _same(table.rows[key].values, row.values):
            table.conflicts.setdefault(key, []).append(row.values)
    return table


def _sample(table: Table, also: Collection[Key]) -> Table:
    """``SAMPLE_ROWS`` rows spread over the table, the rows ``also`` and those it holds with two
    values."""
    keys = list(table.rows)
    step = max(1.0, len(keys) / SAMPLE_ROWS)
    picked = {keys[int(n * step)]: None for n in range(min(SAMPLE_ROWS, len(keys)))}
    picked |= {key: None for key in [*also, *table.conflicts] if key in table.rows}
    return Table(
        rows={key: table.rows[key] for key in picked},
        conflicts={key: table.conflicts[key] for key in picked if key in table.conflicts},
        notes=table.notes, sources=table.sources,
    )


def _program_prompt(
    task: str, need: DataNeed, table: Table, program: Call, found: Sequence[Point]
) -> str:
    listed = "\n".join(f"- {point.text}" for point in found) or "(none)"
    short = ""
    if len(table.rows) < need.rows:
        short = f"The table has {len(table.rows)} rows; about {need.rows} were expected. "
    return (
        f"A program collected the data for the task below ({need.rows_mean}), and some of its "
        "rows were read a second time from the same sources. Do not do the task; check the "
        f"program.\n\nTask:\n{task}\n\nThe program, as {program.tool}({program.args_text})\n\n"
        f"{short}Rows where the second reading differs or found nothing:\n{listed}\n\n"
        "Look at the source for these rows. Either may be wrong. A mistake in a program is often "
        "in many rows, also in those not listed. If the program is wrong or leaves rows out, "
        f"correct it, let it print the whole table again and reply {FROM_PROGRAM}. {_form(need)} "
        "If it is right, reply only: PROGRAM IS RIGHT."
    )


def _collect_prompt(task: str, planned: str, need: DataNeed, programs: bool) -> str:
    rule = f"{_program_rule(need)}\n" if programs else ""
    return (
        f"Task:\n{task}\n\nPlanned tool calls:\n{planned}\n\n"
        "Do only the first part of this task now: collect its data. You will compute the answer "
        "later, after the data has been checked, so do not compute it now, and never type the "
        "data into code. Make the calls the data needs. Make calls that do not depend on each "
        "other in the same turn. When a result says there is more, get the rest before you use "
        "it.\n\n"
        f"The data is a table. Its rows: {need.rows_mean}. About {need.rows} rows are expected. "
        f"{_form(need)}\n{rule}"
        "Below the table write one line for each tool result you copied rows from, with the "
        "arguments of its call, such as: SOURCE: https://example.org/results, part 2. Then state "
        "any other fact the task needs that you found. Copy every value from a tool result; "
        "never from memory."
    )


def _form_prompt(need: DataNeed, reply: str, rule: str = "") -> str:
    if rule:
        return (
            f"The last program you ran printed no table that can be read: it failed, printed no "
            "row in the right form, or printed over 20,000 characters, which are cut.\n"
            f"Your reply was:\n{reply}\n\nGive the table now. {_form(need)}\n{rule}"
        )
    return (
        f"This reply should have been a table, but its form cannot be read:\n{reply}\n\n"
        f"Write the same data again, changing no value. {_form(need)}"
    )


def _sums(need: DataNeed, table: Table) -> str:
    """The sum of each value column that is all numbers, to check a copy of the table against."""
    parts = []
    for n, name in enumerate(need.values):
        column = [_value(row.values[n]) for row in table.rows.values()]
        if all(re.fullmatch(r"-?\d+(\.\d+)?", value) for value in column):
            parts.append(f"sum of {name}: {format(sum(map(Decimal, column)), 'f')}")
    return "".join(f"; {part}" for part in parts)


def block(need: DataNeed, collected: Collected) -> str:
    """The table as the later prompts show it."""
    table = collected.table
    assert table is not None
    notes = f"\n\nNotes made while collecting it:\n{table.notes}" if table.notes else ""
    left = ""
    if collected.open:
        shown = "\n".join(f"- {text}" for text in collected.open[:MAX_OPEN_SHOWN])
        more = len(collected.open) - MAX_OPEN_SHOWN
        others = "the others were read twice with the same result"
        if collected.program is not None:
            others = "a program took them all from the sources, so others may be wrong too"
        left = (
            f"\n\nThese rows are not confirmed; {others}:\n"
            f"{shown}" + (f"\n- and {more} more rows" if more > 0 else "")
        )
    elif collected.program is not None:
        left = "\n\nA program took the rows from the sources; a sample was read again and agreed."
    return (
        f"Data already collected for this task ({need.rows_mean}; values: {need.value_format}). "
        f"Rows: {len(table.rows)}{_sums(need, table)}.\n"
        f"{_line(*need.keys, *need.values)}\n{_show(list(table.rows.values()))}{left}{notes}"
    )


async def collect(
    task: str, planned: str, need: DataNeed, work: Ask, read: Read,
    calls: Callable[[], Sequence[Call]], reads: set[str],
    room: Callable[[], bool] = lambda: True, runs: Collection[str] = (),
    sources: Callable[[], Awaitable[Sequence[Call]]] | None = None,
) -> Collected:
    """Collect the table, have it read again and settle what differs. ``work`` and ``read`` ask
    the executor and the reader; ``calls`` gives the executor's calls so far, and ``reads`` names
    the tools whose results are sources, ``runs`` those that run programs. ``sources`` gives the
    calls with the pages the programs read, for the second reading."""

    async def second_reading(part: Table, sample: bool = False) -> Readings:
        given = calls() if sources is None else await sources()
        return await readings(task, need, part, given, reads, read, room, sample)

    reply = await work(_collect_prompt(task, planned, need, bool(runs)))
    table = parse(need, reply)
    if runs and FROM_PROGRAM in reply.upper() and len(table.rows) < need.rows / 2:
        printed = _printed(need, calls(), runs)
        if printed is None:
            again = await work(_form_prompt(need, reply, _program_rule(need)))
            printed = _printed(need, calls(), runs) if FROM_PROGRAM in again.upper() else None
            if printed is None:
                reply, table = again, parse(need, again)
        if printed:
            return await _check_program(
                task, need, table, printed, reply, work, second_reading,
                lambda: _printed(need, calls(), runs), room,
            )
    if not table.rows and "|" not in reply and len(reply.splitlines()) < need.rows / 2:
        return Collected(None, reply)  # not a table in another form
    if not table.rows:
        table = parse(need, await work(_form_prompt(need, reply)))
        if not table.rows:
            return Collected(None, reply)
    second = await second_reading(table)
    found = points(table, second)
    short = len(table.rows) < need.rows
    # Without any second reading, looking every row up again would be the whole work once more.
    listed = found[:MAX_POINTS] if second.found or second.extra else [
        point for point in found if point.kind != "unread"
    ]
    asked = {point.key for point in listed}
    still = [point.text for point in found if point.key not in asked]
    if (listed or short) and room():
        answer = await work(_settle_prompt(task, need, table, listed, short))
        still = _settle(need, table, listed, answer) + still
    else:
        still = [point.text for point in found]
    return Collected(table, reply, still)


async def _check_program(
    task: str, need: DataNeed, typed: Table, printed: tuple[Table, Call], reply: str, work: Ask,
    second_reading: Callable[[Table, bool], Awaitable[Readings]],
    print_again: Callable[[], tuple[Table, Call] | None], room: Callable[[], bool],
) -> Collected:
    """Check a table that a program made. It makes no slips in single rows: when it is wrong, it
    is wrong in many, so a sample shows it, and the program is corrected instead of the rows."""
    table, program = _with_typed(printed[0], typed), printed[1]
    part = _sample(table, typed.rows)
    second = await second_reading(part, True)
    second.extra.clear()  # rows outside the sample are not missing
    found = points(part, second)
    if (found or len(table.rows) < need.rows) and room():
        answer = await work(_program_prompt(task, need, table, program, found))
        new = print_again() if FROM_PROGRAM in answer.upper() else None
        if new:
            gone = [point for point in found if point.key not in new[0].rows]
            table, program = new
            table.notes, table.sources = typed.notes, typed.sources
            # The same rows again, which have a second reading, and what is unclear now.
            asked = {key: table.rows[key] for key in part.rows if key in table.rows}
            asked |= {key: table.rows[key] for key in table.conflicts}
            found = points(Table(rows=asked, conflicts=table.conflicts), second) + gone
    return Collected(table, reply, [point.text for point in found], program)
