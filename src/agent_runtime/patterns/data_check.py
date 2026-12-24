"""The data check of pattern ``plan_cover_verify`` (mode ``ultra``, ADR-0015): when a task needs
many single values copied out of tool results, check the copies before anything is computed.

The coverage check sees that a page was opened, not whether its numbers were copied right. Here
the planner says what table the task needs, and

1. **collect**: the executor makes its lookups and hands in only the table, one row per line;
2. **read again**: the ``reader``, an agent without tools, gets the stored results one by one with
   the table's row labels, not its values, and copies the values itself. It also names rows the
   table lacks;
3. **compare** is code: rows whose two readings differ, rows only one of them has, and a table
   shorter than planned;
4. **look up again**: the executor gets those rows, with both values and the call each came from,
   opens the results again and settles them. Once, and only when something differed.

The executor then does the task from the checked table. This module holds the parts that are code
and the prompts; ``collect`` runs the steps.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from agent_runtime.patterns.tool_calls import Call

__all__ = ["DataNeed", "Row", "Table", "block", "collect", "doubts", "parse", "readings"]

MAX_READS = 40  # results the reader gets, best first
MAX_DRY_READS = 4  # in a row that gave nothing new, then it stops
READ_CHARS = 30_000  # of a result per read; a longer one is read in parts
MAX_DOUBTS = 80  # rows looked up again
MAX_NOTES_CHARS = 4000  # what the executor says beside the table

Ask = Callable[[str], Awaitable[str]]
Key = tuple[str, ...]


class DataNeed(BaseModel):
    """The table of values a task needs."""

    rows_mean: str = Field(description="What one row is, and which rows the table must have")
    keys: list[str] = Field(description="The columns that together name one row", min_length=1)
    values: list[str] = Field(description="The columns copied from the results", min_length=1)
    value_format: str = Field(
        description="How to write a value, and what to write when a row has none, such as 0"
    )
    rows: int = Field(description="How many rows the complete table has, as well as you can tell")


@dataclass
class Row:
    keys: Key  # as written
    values: Key


@dataclass
class Table:
    """Rows by comparable key, in the order given."""

    rows: dict[Key, Row] = field(default_factory=dict)
    conflicts: list[Key] = field(default_factory=list)  # given twice, with different values
    notes: str = ""


def _plain(text: str) -> str:
    """A cell as a comparison sees it: case, spaces, Markdown marks and number format aside."""
    text = " ".join(re.sub(r"[*`]", "", text).split()).casefold()
    if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?|[+-]?\d+(\.\d+)?", text):
        text = text.replace(",", "").lstrip("+")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        sign, digits = ("-", text[1:]) if text.startswith("-") else ("", text)
        text = sign + (digits.lstrip("0") or "0")
    return text


def _same(left: Key, right: Key) -> bool:
    return tuple(map(_plain, left)) == tuple(map(_plain, right))


def _cells(line: str) -> list[str]:
    line = line.strip().strip("`").strip()
    if "|" not in line:
        return []
    return [cell.strip() for cell in line.removeprefix("|").removesuffix("|").split("|")]


def parse(need: DataNeed, text: str) -> Table:
    """The table in an executor's reply: its lines with exactly one cell per column. A header and
    a Markdown rule are skipped; every other line is a note."""
    table, notes = Table(), []
    width, header = len(need.keys) + len(need.values), _key([*need.keys, *need.values])
    for line in text.splitlines():
        cells = _cells(line)
        if len(cells) != width:
            if line.strip().strip("`"):
                notes.append(line.strip())
            continue
        if _key(cells) == header or all(re.fullmatch(r":?-+:?", cell) for cell in cells):
            continue
        row = Row(tuple(cells[: len(need.keys)]), tuple(cells[len(need.keys) :]))
        key = _key(row.keys)
        if key in table.rows:
            if not _same(table.rows[key].values, row.values):
                table.conflicts.append(key)
            continue
        table.rows[key] = row
    table.notes = "\n".join(notes)[:MAX_NOTES_CHARS]
    return table


def _key(cells: Sequence[str]) -> Key:
    return tuple(map(_plain, cells))


def _line(*cells: str) -> str:
    return f"| {' | '.join(cells)} |"


def _show(rows: Sequence[Row]) -> str:
    return "\n".join(_line(*row.keys, *row.values) for row in rows)


def block(need: DataNeed, table: Table) -> str:
    """The checked table as the later prompts show it."""
    notes = f"\n\nNotes made while collecting it:\n{table.notes}" if table.notes else ""
    return (
        f"Data already collected for this task and checked against its sources "
        f"({len(table.rows)} rows; {need.rows_mean}; values: {need.value_format}):\n"
        f"{_line(*need.keys, *need.values)}\n{_show(list(table.rows.values()))}{notes}"
    )


# -- the second reading --------------------------------------------------------------------------


@dataclass
class Readings:
    """What the reader copied: per row its values and the call they came from, in the order
    read; and rows the table lacks."""

    found: dict[Key, list[tuple[Key, str]]] = field(default_factory=dict)
    extra: dict[Key, tuple[Row, str]] = field(default_factory=dict)


@dataclass
class _Page:
    source: str
    text: str


def _pages(calls: Sequence[Call], reads: set[str]) -> list[_Page]:
    """The results to read: each different one of a read tool once, long ones in parts cut at
    line ends."""
    pages: list[_Page] = []
    seen: set[str] = set()
    for call in calls:
        if call.tool not in reads or call.outcome != "success" or call.text in seen:
            continue
        seen.add(call.text)
        rest, source = call.text, f"{call.tool}({call.args_text})"
        while rest:
            cut = len(rest)
            if cut > READ_CHARS:
                cut = rest.rfind("\n", READ_CHARS // 2, READ_CHARS) + 1 or READ_CHARS
            pages.append(_Page(source, rest[:cut]))
            rest = rest[cut:]
    return pages


def _names(page: _Page, rows: Sequence[Key]) -> set[str]:
    """The key cells of ``rows`` the page shows, as whole words."""
    text = f"{page.source}\n{page.text}".casefold()
    return {
        cell for cell in {cell for row in rows for cell in row}
        if cell in text and re.search(rf"(?<!\w){re.escape(cell)}(?!\w)", text)
    }


def _best(shown: Sequence[set[str]], rows: Sequence[Key]) -> int | None:
    """The page, by what each shows, that names the most of ``rows``: a row counts by the share
    of its key cells, once that is half of them. ``None`` when no page names any."""
    scores = []
    for cells in shown:
        shares = [sum(cell in cells for cell in row) / len(row) for row in rows]
        scores.append(sum(share for share in shares if share >= 0.5))
    best = max(range(len(scores)), key=scores.__getitem__, default=None)
    return best if best is not None and scores[best] else None


def _read_prompt(task: str, need: DataNeed, table: Table, page: _Page) -> str:
    labels = "\n".join(
        f"{n} | {' | '.join(row.keys)}" for n, row in enumerate(table.rows.values(), 1)
    )
    return (
        f"Copy values out of one tool result. They are for this task, which you must not do "
        f"yourself:\n{task}\n\nRows wanted ({need.rows_mean}), as number | "
        f"{' | '.join(need.keys)}:\n{labels}\n\n"
        f"The tool call was {page.source} and its result, or a part of it, is:\n{page.text}\n\n"
        f"For every wanted row whose {' and '.join(need.values)} this result states, reply with "
        f"one line: number | {' | '.join(need.values)}. Write values like this: "
        f"{need.value_format}. Count table columns with care. If the result states a row the "
        f"task needs that is missing from the list, reply with one line: NEW | "
        f"{' | '.join([*need.keys, *need.values])}. Leave out every row this result does not "
        "state; never guess or use what you remember. Reply with these lines only, or with NONE."
    )


def _take(need: DataNeed, table: Table, page: _Page, reply: str, into: Readings) -> bool:
    """Add one reply to ``into``; whether it said anything new."""
    labels, new = list(table.rows), False
    for line in reply.splitlines():
        cells = _cells(line)
        if not cells:
            continue
        head, rest = cells[0].strip("*. "), tuple(cells[1:])
        if head.isdigit() and 1 <= int(head) <= len(labels):
            key = labels[int(head) - 1]
            if len(rest) == len(need.keys) + len(need.values):  # it repeated the label
                rest = rest[len(need.keys) :]
            if len(rest) != len(need.values) or not all(rest):
                continue
            new = new or key not in into.found
            into.found.setdefault(key, []).append((rest, page.source))
        elif head.casefold() == "new" and len(rest) == len(need.keys) + len(need.values):
            row = Row(rest[: len(need.keys)], rest[len(need.keys) :])
            key = _key(row.keys)
            if key not in table.rows and key not in into.extra and all(rest):
                into.extra[key] = (row, page.source)
                new = True
    return new


async def readings(
    task: str, need: DataNeed, table: Table, calls: Sequence[Call], reads: set[str], read: Ask
) -> Readings:
    """Have the results read again, those that name the most unread rows first, until every row
    has a second reading or nothing more turns up."""
    result = Readings()
    pages, dry = _pages(calls, reads), 0
    shown = [_names(page, list(table.rows)) for page in pages]
    for _ in range(MAX_READS):
        unread = [key for key in table.rows if key not in result.found]
        best = _best(shown, unread) if unread else None
        if best is None or dry == MAX_DRY_READS:
            break
        page = pages.pop(best)
        shown.pop(best)
        new = _take(need, table, page, await read(_read_prompt(task, need, table, page)), result)
        dry = 0 if new else dry + 1
    return result


def doubts(need: DataNeed, table: Table, read: Readings) -> list[str]:
    """What the two readings do not settle, one line each, the plainest first. A row is settled
    when any reading of it gave the table's values."""
    differ, extra, unread = [], [], []
    for key, row in table.rows.items():
        label, seen = _line(*row.keys), read.found.get(key, [])
        if key in table.conflicts:
            differ.append(f"{label}: the table had this row twice with different values")
        elif seen and not any(_same(values, row.values) for values, _ in seen):
            values, source = seen[0]
            differ.append(
                f"{label}: the table says {' | '.join(row.values)}, a second reading of "
                f"{source} says {' | '.join(values)}"
            )
        elif not seen:
            unread.append(f"{label}: a second reading found this row in none of the results")
    for row, source in read.extra.values():
        extra.append(
            f"{_line(*row.keys)}: not in the table; a second reading of {source} says "
            f"{' | '.join(row.values)}"
        )
    if len(table.rows) < need.rows:
        extra.append(
            f"The table has {len(table.rows)} rows; about {need.rows} were expected. Find the "
            "missing ones, if they exist."
        )
    return differ + extra + unread


# -- the steps -----------------------------------------------------------------------------------


def _collect_prompt(task: str, planned: str, need: DataNeed) -> str:
    return (
        f"Task:\n{task}\n\nPlanned tool calls:\n{planned}\n\n"
        "Do only the first part of this task now: collect its data. You will compute the answer "
        "later, after the data has been checked, so do not compute it now. Make the calls that "
        "are needed for the data. Make calls that do not depend on each other in the same turn. "
        "When a result says there is more, get the rest before you use it.\n\n"
        f"The data is a table. Its rows: {need.rows_mean}. About {need.rows} rows are expected. "
        f"Its values: {need.value_format}. Reply with one line per row, every row written out, "
        f"also those whose value counts for nothing:\n{_line(*need.keys, *need.values)}\n"
        "Below the table, state any other fact the task needs that you found. Copy every value "
        "from a tool result; never from memory."
    )


def _settle_prompt(task: str, need: DataNeed, table: Table, listed: Sequence[str]) -> str:
    problems = "\n".join(f"- {line}" for line in listed)
    header = _line(*need.keys, *need.values)
    return (
        f"Another worker collected data for this task:\n{task}\n\nThe table so far "
        f"({need.rows_mean}; values: {need.value_format}):\n{header}\n"
        f"{_show(list(table.rows.values()))}\n\nIts values were read a second time from the same "
        f"tool results. These points are open:\n{problems}\n\n"
        "Settle each point: make the tool call that shows the row, look, and decide what the "
        "source really says. Either reading may be wrong. A row may also be in the table already "
        "under a slightly different name; then it is not missing. Do not do the task itself. "
        f"Reply with one line for every row you settled, in the table's form, with the names the "
        f"table uses, also when its value stays as it is:\n{header}\n"
        f"To take a wrong row out of the table, write: REMOVE | {' | '.join(need.keys)}"
    )


def _settle(need: DataNeed, table: Table, reply: str) -> set[Key]:
    """Apply the settled rows to ``table``; the keys that were settled."""
    settled: set[Key] = set()
    kept = []
    for line in reply.splitlines():
        cells = _cells(line)
        if not cells or cells[0].casefold() != "remove":
            kept.append(line)
        elif len(cells) in (len(need.keys) + 1, len(need.keys) + len(need.values) + 1):
            key = _key(cells[1 : len(need.keys) + 1])
            table.rows.pop(key, None)
            settled.add(key)
    for key, row in parse(need, "\n".join(kept)).rows.items():
        if key not in settled and all(row.values):
            table.rows[key] = row
            settled.add(key)
    table.conflicts = [key for key in table.conflicts if key not in settled]
    return settled


async def collect(
    task: str, planned: str, need: DataNeed, work: Ask, read: Ask,
    calls: Callable[[], Sequence[Call]], reads: set[str],
) -> tuple[Table | None, str, list[str]]:
    """Collect the table, have it read again and settle what differs. ``work`` and ``read`` ask
    the executor and the reader; ``calls`` gives the executor's calls so far, and ``reads`` names
    the tools whose results are sources. Returns the table (``None`` when the executor gave
    none), its first reply, and the differing rows it left unsettled."""
    reply = await work(_collect_prompt(task, planned, need))
    table = parse(need, reply)
    if not table.rows:
        return None, reply, []
    read_again = await readings(task, need, table, calls(), reads, read)
    listed = doubts(need, table, read_again)
    if not listed:
        return table, reply, []
    before = {
        key for key, row in table.rows.items()
        if key in table.conflicts or (
            read_again.found.get(key)
            and not any(_same(values, row.values) for values, _ in read_again.found[key])
        )
    }
    settled = _settle(
        need, table, await work(_settle_prompt(task, need, table, listed[:MAX_DOUBTS]))
    )
    left = [_line(*table.rows[key].keys, *table.rows[key].values) for key in before - settled]
    return table, reply, sorted(left)
