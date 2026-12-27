"""The ``plan_cover_verify`` pattern (mode ``ultra``, ADR-0012): plan the lookups, do the work,
let code check that every lookup was made and finished, and review only what is flagged.

Roles, from the mode's ``roles``:

- ``planner`` (required): lists the lookups the task needs, as typed data, from the task and the
  executor's tools. Skipped when the executor has no tools.
- ``executor`` (optional): does the task; defaults to the task's own agent.
- ``reviewer`` (required unless ``review`` is ``never``): judges a flagged answer, as in
  ``plan_execute_review``.

- ``reader`` (required when ``data_check`` is on): copies values out of tool results a second
  time. An agent without tools.

Flow: plan, work, cover, then fill while there are gaps, then review if needed.

**Data check** (mode field ``data_check``, off by default; ``auto`` turns it on): when the plan
says the task needs a table of at least ``data_min_rows`` values from the results, the executor
first collects only that table, the reader copies it again from the same results, code compares the
two, and the executor settles the rows that differ (``data_check``). It then works from the checked
table. Not used when the executor has a tool that writes.

**Cover** is code (``gaps``), not a model. A gap is

- a planned lookup never made: the plan names a tool more often than the executor called it with
  different arguments (pages of one list count once);
- a list left unfinished: a result whose tool entry declares ``more`` says there is more, and no
  call fetched it;
- a failed call to a read tool with neither the same call nor a later one to that tool succeeding.
  Once the tool has failed in ``GIVE_UP_TURNS`` turns without working since, it counts as out of
  order: its calls are no longer asked for, and the reviewer decides.

**Fill**: the executor gets the gaps and the results so far and finishes the work, at most
``max_fills`` times. It may instead say why a gap does not matter (``NOT NEEDED P2: reason``);
that never settles it alone, it only passes the question to the reviewer. An executor with an
``output_schema`` cannot write such a line, so its missing planned lookups go to the reviewer.

**Review** runs when ``review`` is ``always``, or ``flagged`` (the default) and there was a gap,
a denied call, a failed call to a tool with side effects, a tool out of order, or evidence too long
to show in full. A
rejection sends the work back while fills remain.

The pattern never returns an answer with open gaps or a rejection: the task fails with
``NotVerified``, whose message lists the reasons. ``review``, ``max_fills`` and the vote's
settings are mode fields, and run parameters where the mode lists them as overridable.

**Vote** (mode field ``vote``, off by default) does all of the above again from the start and
returns the answer that two runs agree on; a third run settles a difference. With three different
answers the task fails with ``NotVerified``. ``auto`` votes only when the first run made at least
``vote_min_calls`` tool calls, so a simple task pays for one run. The plan's length is not used:
one entry can stand for dozens of calls. Whatever ``vote`` says, there is one run only when

- an agent of the task has a tool that does more than read, so nothing is done twice; or
- the first answer is not short (``ballot``), because long texts rarely match.

A run that ends in ``NotVerified`` has no vote. Each run is held to the mode's budgets on its own,
so a voted task may use up to three times those budgets.

Agents run strictly one after another, as a durable engine needs; the calls of one executor turn
may run in parallel. The tool list comes from a recorded step, so a recovered task sees the same.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, create_model

from agent_runtime.contracts import AgentFactory, ConfigError, ResolvedRun
from agent_runtime.patterns import (
    budget_left,
    data_check,
    gate_step,
    note_accepted,
    note_attempt,
    register,
    role_agent,
    run_agent,
    run_agent_output,
    separate_usage,
    try_agent,
)
from agent_runtime.patterns.plan_execute_review import parse_verdict, review_prompt
from agent_runtime.patterns.tool_calls import Call, evidence, tool_calls, was_cut

__all__ = ["NotVerified", "ballot", "check", "gaps", "plan_cover_verify"]

DATA_CHECKS = ("never", "auto")
PLAN_TRIES = 2  # for a plan that can be read
MAX_PAGES = 40  # that programs read, loaded again for the second reading
REVIEWS = ("flagged", "always", "never")
VOTES = ("never", "auto", "always")
MAX_RUNS = 3  # of a voted task
MAX_BALLOT_CHARS = 200
MAX_BALLOT_WORDS = 5  # of an answer without an "ANSWER:" line
MAX_LOOKUPS = 40
MAX_DESCRIPTION_CHARS = 400
MAX_REASON_CHARS = 4000  # of a failed task's error
# The data check stops reading when less than this is left of the task's budget, for the answer.
DATA_RESERVE_REQUESTS = 15
DATA_RESERVE_SHARE = 0.25
GIVE_UP_TURNS = 3  # a tool that failed in this many turns, and not worked since, is out of order

_WAIVER = re.compile(r"^\W*NOT NEEDED\W+([PC]\d+)\b\W*(.*)$", re.IGNORECASE | re.MULTILINE)
_ANSWER = re.compile(r"^[\s*_`#>]*(?:final\s+)?answer[\s*_`]*:(.*)$", re.IGNORECASE)
_NUMBER = re.compile(r"-?(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d+)?")


class NotVerified(Exception):
    """The answer had open gaps, the reviewer rejected it, or a vote found no two answers that
    agree; the message says which."""


class Lookup(BaseModel):
    """One planned lookup."""

    tool: str
    purpose: str
    depends_on: list[int] = Field(default=[], description="Numbers of the lookups it needs first")


def _settings(run: ResolvedRun) -> tuple[str, int]:
    review = run.params.get("review", run.mode.review)
    if review not in REVIEWS:
        raise ConfigError(f"review must be one of {list(REVIEWS)}, got {review!r}")
    fills = run.params.get("max_fills", run.mode.max_fills)
    if isinstance(fills, bool) or not isinstance(fills, int) or fills < 0:
        raise ConfigError(f"max_fills must be a whole number >= 0, got {fills!r}")
    return review, fills


def _vote_settings(run: ResolvedRun) -> tuple[str, int]:
    vote = run.params.get("vote", run.mode.vote)
    if vote not in VOTES:
        raise ConfigError(f"vote must be one of {list(VOTES)}, got {vote!r}")
    least = run.params.get("vote_min_calls", run.mode.vote_min_calls)
    if isinstance(least, bool) or not isinstance(least, int) or least < 0:
        raise ConfigError(f"vote_min_calls must be a whole number >= 0, got {least!r}")
    return vote, least


def _data_settings(run: ResolvedRun) -> tuple[str, int]:
    data = run.params.get("data_check", run.mode.data_check)
    if data not in DATA_CHECKS:
        raise ConfigError(f"data_check must be one of {list(DATA_CHECKS)}, got {data!r}")
    least = run.params.get("data_min_rows", run.mode.data_min_rows)
    if isinstance(least, bool) or not isinstance(least, int) or least < 1:
        raise ConfigError(f"data_min_rows must be a whole number >= 1, got {least!r}")
    return data, least


def check(run: ResolvedRun) -> None:
    """Raise ConfigError unless the mode names its roles and its settings are valid."""
    role_agent(run, "planner")
    review, _ = _settings(run)
    _vote_settings(run)
    if review != "never":
        role_agent(run, "reviewer")
    if _data_settings(run)[0] != "never":
        role_agent(run, "reader")
    if run.mode.context.mask_after is not None:
        raise ConfigError(
            f"mode {run.mode.id!r}: pattern 'plan_cover_verify' checks the tool results, so it "
            "cannot run with context.mask_after"
        )


# -- the coverage check --------------------------------------------------------------------------


def gaps(plan: Sequence[Lookup], tools: Sequence[dict[str, Any]], calls: Sequence[Call]) -> dict:
    """What is still missing, by id: ``P<n>`` for the plan's lookup n, ``C<n>`` for what call n
    left open. An id keeps its meaning as more calls are added. See the module docstring."""
    known = {tool["name"]: tool for tool in tools}
    found: dict[str, str] = {}
    # Calls that succeeded or were denied (a person's decision is final), without repeats.
    made = [c for c in calls if c.tool in known and c.outcome in ("success", "denied")]
    # A failed write may have taken effect, so the plan never asks for it again.
    broken = _out_of_order(calls)
    tried = made + [
        c
        for c in calls
        if _uncertain(c, known) or (c.tool in broken and c.outcome not in ("success", "denied"))
    ]
    lists = {(c.tool, _key(c.args, _page_argument(known[c.tool]))) for c in tried}
    seen: dict[str, int] = {}
    for n, lookup in enumerate(plan, 1):
        seen[lookup.tool] = seen.get(lookup.tool, 0) + 1
        if seen[lookup.tool] > sum(tool == lookup.tool for tool, _ in lists):
            found[f"P{n}"] = f"planned lookup not made: {lookup.tool}, to {lookup.purpose}"
    checked: set[tuple[str, str]] = set()
    for n, call in enumerate(calls, 1):
        if call.tool not in known:
            continue
        shown = f"{call.tool}({call.args_text})"
        if call.outcome not in ("success", "denied"):
            again = any(
                c.tool == call.tool and (_key(c.args) == _key(call.args) or c.turn > call.turn)
                for c in made
            )
            if known[call.tool]["effects"] == "read" and not again and call.tool not in broken:
                found[f"C{n}"] = f"failed and was not made again: {shown} -> {call.text[:300]}"
            continue
        key = (call.tool, _key(call.args))
        more = known[call.tool]["more"]
        if call.outcome == "denied" or more is None or key in checked:
            continue
        checked.add(key)
        value = _field(call.content, more["field"])
        if value is None or value is False or value == "":
            continue
        if not any(_continues(c, call, more["argument"], value) for c in made):
            wanted = "" if value is True else f"={json.dumps(value, ensure_ascii=False)}"
            found[f"C{n}"] = (
                f"list not finished: {shown} returned {more['field']}="
                f"{json.dumps(value, ensure_ascii=False)}; call {call.tool} again with the next "
                f"{more['argument']}{wanted}"
            )
    return found


def _out_of_order(calls: Sequence[Call]) -> set[str]:
    """Tools that failed in ``GIVE_UP_TURNS`` turns after they last worked."""
    turns: dict[str, set[int]] = {}
    for call in calls:
        if call.outcome in ("success", "denied"):
            turns.pop(call.tool, None)
        else:
            turns.setdefault(call.tool, set()).add(call.turn)
    return {tool for tool, failed in turns.items() if len(failed) >= GIVE_UP_TURNS}


def _uncertain(call: Call, known: dict[str, dict[str, Any]]) -> bool:
    """A call to a tool with side effects that did not succeed: whether it did its work is not
    known, or a person denied it."""
    return (
        call.tool in known
        and known[call.tool]["effects"] != "read"
        and call.outcome != "success"
    )


def _page_argument(tool: dict[str, Any]) -> str | None:
    return tool["more"]["argument"] if tool["more"] else None


def _key(args: dict[str, Any], without: str | None = None) -> str:
    """The arguments as comparable text: ``2`` and ``"2"`` are equal, ``None`` is left out."""
    kept = {
        name: value if isinstance(value, dict | list) else str(value)
        for name, value in args.items()
        if value is not None and name != without
    }
    return json.dumps(kept, sort_keys=True, default=str)


def _field(content: Any, path: str) -> Any:
    """The value at the dotted ``path`` of a result: an object, or its JSON text."""
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except ValueError:
            return None
    if isinstance(content, BaseModel):
        content = content.model_dump(mode="json")
    for name in path.split("."):
        if not isinstance(content, dict):
            return None
        content = content.get(name)
    return content


def _continues(later: Call, call: Call, argument: str, value: Any) -> bool:
    """Whether ``later`` fetched what ``call`` said comes next. ``True`` ("has more") names no
    page, so any later page does. A cursor (text that is no number) identifies the list by
    itself; a page number needs the same other arguments."""
    if later.tool != call.tool or argument not in later.args:
        return False
    page = str(later.args[argument])
    same_list = _key(later.args, argument) == _key(call.args, argument)
    if value is True:
        return same_list and later.turn >= call.turn and page != str(call.args.get(argument))
    cursor = isinstance(value, str) and not value.isdigit()
    return page == str(value) and (same_list or cursor)


# -- prompts -------------------------------------------------------------------------------------


def _catalog(tools: Sequence[dict[str, Any]]) -> str:
    lines = []
    for tool in tools:
        schema = tool["parameters"]
        required = schema.get("required", [])
        args = ", ".join(
            name if name in required else f"{name} (optional)"
            for name in schema.get("properties", {})
        )
        description = " ".join((tool["description"] or "").split())[:MAX_DESCRIPTION_CHARS]
        lines.append(f"- {tool['name']}({args}): {description}")
    return "\n".join(lines)


def _plan_prompt(task: str, tools: Sequence[dict[str, Any]], data_rows: int | None = None) -> str:
    data = ""
    if data_rows is not None:
        data = (
            f"\n\nIf the answer needs {data_rows} or more single values copied out of the tool "
            "results, such as the numbers of long tables, also describe in data the table to "
            "collect: one row for each thing that has values of its own, at the level the sources "
            "state them, before anything is added up or converted. Leave data out when fewer "
            "values are needed. A value that is read in a result counts, even when code adds it "
            "up later."
        )
    return (
        f"Task:\n{task}\n\nTools the worker has:\n{_catalog(tools)}\n\n"
        "List the tool calls the worker must make to do this task correctly, in order. You "
        "cannot call the tools yourself. List only calls the task needs. When a call has to be "
        "made for each item of a list that is not known yet, list it once and say so in its "
        "purpose; the pages of one list are one entry too. In depends_on give the numbers "
        f"(from 1) of the entries whose results a call needs.{data}"
    )


def _need_prompt(task: str, plan: Sequence[Lookup], data_rows: int) -> str:
    return (
        f"Task:\n{task}\n\nPlanned tool calls:\n{_planned(plan)}\n\n"
        "The plan has no valid description of a table to collect. First count in rows_to_copy how "
        "many rows of values the worker must copy out of the tool results: one row for each "
        "thing that has values of its own, at the level the sources state them, before anything "
        "is added up or converted. A value that is read in a result counts, even when code adds "
        f"it up later. If that is {data_rows} or more, describe the table of these rows in data. "
        "If not, leave data out."
    )


def _planned(plan: Sequence[Lookup]) -> str:
    lines = []
    for n, lookup in enumerate(plan, 1):
        after = f" (after {', '.join(f'P{d}' for d in lookup.depends_on)})"
        lines.append(f"P{n}. {lookup.tool}: {lookup.purpose}{after if lookup.depends_on else ''}")
    return "\n".join(lines)


def _work_prompt(task: str, plan: Sequence[Lookup]) -> str:
    if not plan:
        return task
    return (
        f"Task:\n{task}\n\nPlanned tool calls:\n{_planned(plan)}\n\n"
        "Do the task. Make every planned call, and any other the task needs. Make calls that do "
        "not depend on each other in the same turn. When a result says there is more, get the "
        "rest before you use it. Then reply with the result only."
    )


def _compute_prompt(task: str, plan: Sequence[Lookup], program: Call | None = None) -> str:
    code = "copy every row of the table into it"
    shown = ""
    if program is not None:
        code = (
            "let it make the table again with the program below instead of typing the rows, and "
            "add a row of the table only if the program does not print it"
        )
        others = {key: value for key, value in program.args.items() if key != "code"}
        shown = (
            f"\n\nThe program that made the table, a call of {program.tool} with "
            f"{json.dumps(others, ensure_ascii=False)}:\n{program.args.get('code', '')}"
        )
    return (
        f"Task:\n{task}\n\nPlanned tool calls:\n{_planned(plan)}\n\n"
        "Do the task from the data already collected above; do not collect it again. The planned "
        f"calls for that data are done; make the others. When you use code, {code}, and first let "
        "the code check the number of rows and the sums given with the table, so that a slip "
        "shows. Look up only what is still missing. Then reply with the result only."
        f"{shown}"
    )


def _again_prompt(
    task: str, plan: Sequence[Lookup], calls: Sequence[Call], draft: str, problems: str
) -> str:
    planned = f"Planned tool calls:\n{_planned(plan)}\n\n" if plan else ""
    done = f"Tool calls made so far, with their results:\n{evidence(calls)}\n\n" if calls else ""
    return (
        f"Task:\n{task}\n\n{planned}{done}Previous result:\n{draft}\n\n{problems}\n\n"
        "Do not repeat calls whose results you have. Then reply with the complete corrected "
        "result only."
    )


def _fill_text(open_gaps: dict[str, str]) -> str:
    listed = "\n".join(f"{key}: {text}" for key, text in open_gaps.items())
    first = next(iter(open_gaps))
    return (
        f"The previous result cannot be accepted, because work is missing:\n{listed}\n\n"
        "Make the missing calls now and correct the result. Only if one is truly not needed for "
        f'this task, start your reply with a line such as "NOT NEEDED {first}: <the reason>".'
    )


def _waivers(output: str) -> tuple[str, dict[str, str]]:
    """The answer without its ``NOT NEEDED`` lines, and their reasons by gap id."""
    reasons = {m[1].upper(): m[2].strip() for m in _WAIVER.finditer(output) if m[2].strip()}
    return _WAIVER.sub("", output).strip(), reasons


# -- the vote ------------------------------------------------------------------------------------


def _number(text: str) -> str:
    """A number without thousands commas or trailing zeros; any other text as it is."""
    if not _NUMBER.fullmatch(text):
        return text
    return format(Decimal(text.replace(",", "")).normalize(), "f")


def _items(word: str) -> list[str]:
    """The items of a list written without spaces, ``1,8,9`` as ``1, 8, 9``; a number with
    thousands commas is one item."""
    if "," not in word:
        return [word]
    body, end = (word[:-1], ",") if word.endswith(",") else (word, "")
    items = [_number(body)] if _NUMBER.fullmatch(body) else body.split(",")
    return [item + "," for item in items[:-1]] + [items[-1] + end]


def ballot(answer: str) -> str | None:
    """What a vote compares: a JSON object or list, the value of a last line ``ANSWER: ...``, or
    an answer of a few words. Case, Markdown marks, number
    format and the spaces of a list do not count. ``None`` for
    any other answer."""
    text = answer.strip()
    try:
        data = json.loads(text, parse_int=_number, parse_float=_number)
    except ValueError:
        data = None
    if isinstance(data, dict | list):
        key = json.dumps(data, sort_keys=True, ensure_ascii=False)
        return key if len(key) <= MAX_BALLOT_CHARS else None
    lines = text.splitlines()
    marked = _ANSWER.match(lines[-1]) if lines else None
    if marked is None and (len(lines) != 1 or len(text.split()) > MAX_BALLOT_WORDS):
        return None
    value = re.sub(r"[*`]", "", marked[1] if marked else text).strip().rstrip(".").casefold()
    value = re.sub(r"^(?:us)?\$\s*", "", value)
    words = [word for part in value.split() for word in _items(part)]
    key = " ".join(_number(word) for word in words)
    return key if 0 < len(key) <= MAX_BALLOT_CHARS else None


# -- the flow ------------------------------------------------------------------------------------


def _loads(value: Any) -> Any:
    """A list or object the model sent as JSON text, as itself."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


async def _plan(
    planner: Any, task: str, tools: Sequence[dict[str, Any]], data_rows: int | None = None
) -> tuple[list[Lookup] | None, data_check.DataNeed | None]:
    """The planned lookups and, when asked for with ``data_rows``, the table the task needs if it
    has at least that many rows. A plan without a table is asked about it once more, by itself:
    planners left it out for tasks that needed one. The lookups are ``None`` when the planner
    gave no plan that can be read: the task goes on without one."""
    names = Literal[tuple(tool["name"] for tool in tools)]  # type: ignore[valid-type]
    lookup = create_model("Lookup", __base__=Lookup, tool=(names, ...))
    lookups = Annotated[list[lookup], BeforeValidator(_loads)]  # type: ignore[valid-type]
    fields: dict[str, Any] = {"lookups": (lookups, Field(max_length=MAX_LOOKUPS))}
    if data_rows is not None:
        table = (Annotated[data_check.MaybeNeed, BeforeValidator(_loads)], None)
        fields["data"] = table
    plan = create_model("Plan", **fields)
    prompt = _plan_prompt(task, tools, data_rows)
    output = None
    for _ in range(PLAN_TRIES):
        output = output or await try_agent(planner, prompt, role="planner", output_type=plan)
    found = output.lookups if output is not None else None
    need = getattr(output, "data", None)
    if data_rows is not None and need is None:
        ask = create_model("Table", rows_to_copy=(data_check.RowCount, ...), data=table)
        prompt = _need_prompt(task, found or [], data_rows)
        second = await try_agent(planner, prompt, role="planner", output_type=ask)
        need = getattr(second, "data", None)
    return found, need if need is not None and need.rows >= (data_rows or 0) else None


PAGE = "web page"


async def _sources(calls: list[Call], runs: set[str]) -> list[Call]:
    """``calls``, and the pages that the programs ``runs`` read without the executor seeing them
    whole."""
    urls = dict.fromkeys(
        url for call in calls if call.tool in runs and call.outcome == "success"
        for url in call.args.get("pages") or [] if isinstance(url, str)
    )
    whole: dict[str, str] = {}
    for url in list(urls)[:MAX_PAGES]:
        text = (await gate_step("page", {"url": url}, {}))["text"]
        if text is not None:
            whole[url] = text
    kept = [
        call for call in calls
        if not (isinstance(url := call.args.get("url"), str) and url in whole)
    ]
    return kept + [
        Call(PAGE, {"url": url}, json.dumps({"url": url}), 0, "success", {"url": url, "text": text},
             json.dumps({"url": url, "text": text}, ensure_ascii=False))
        for url, text in whole.items()
    ]


@register("plan_cover_verify", check=check)
async def plan_cover_verify(run: ResolvedRun, agent_for: AgentFactory) -> str:
    vote, least = _vote_settings(run)
    executor_ref = role_agent(run, "executor", default=run.agent.id)
    tools = (await gate_step("tools", {"agent": executor_ref}, {}))["tools"]
    if vote == "never" or not await _reads_only(run, tools):
        return await _attempt(run, agent_for, tools, [])

    answers: dict[str, tuple[int, str]] = {}  # the first attempt and answer for each ballot
    votes: Counter[str] = Counter()
    seen: list[str] = []  # what each run gave, for the error
    for left in range(MAX_RUNS - 1, -1, -1):
        attempt = MAX_RUNS - left
        note_attempt(attempt)
        work: list[Any] = []
        failure: NotVerified | None = None
        answer, key = "", None
        with separate_usage():
            try:
                answer = await _attempt(run, agent_for, tools, work)
                key = ballot(answer)
            except NotVerified as exc:
                failure = exc
        if not seen and (
            (vote == "auto" and len(tool_calls(work)) < least)
            or (failure is None and key is None)
        ):
            if failure is not None:
                raise failure
            return answer
        if key is not None:
            votes[key] += 1
            answers.setdefault(key, (attempt, answer))
            if votes[key] == 2:
                first, answer = answers[key]
                note_accepted(first, voted=True)
                return answer
            seen.append(key)
        else:
            seen.append(f"({failure})" if failure else "(no short answer)")
        if max(votes.values(), default=0) + left < 2:
            break  # no two can agree any more
    listed = "\n".join(f"- run {n}: {text}" for n, text in enumerate(seen, 1))
    raise NotVerified(f"not sure: no two of {len(seen)} runs agree:\n{listed[:MAX_REASON_CHARS]}")


async def _reads_only(run: ResolvedRun, tools: Sequence[dict[str, Any]]) -> bool:
    """Whether no agent of the task has a tool that does more than read, so that running the
    task again changes nothing. ``tools`` are the executor's."""
    found = list(tools)
    for role in ("planner", "reviewer"):
        if role == "planner" or _settings(run)[0] != "never":
            found += (await gate_step("tools", {"agent": role_agent(run, role)}, {}))["tools"]
    return all(tool["effects"] == "read" for tool in found)


async def _attempt(
    run: ResolvedRun, agent_for: AgentFactory, tools: Sequence[dict[str, Any]], work: list[Any]
) -> str:
    """Plan, check the data if the task needs much of it, work, cover, fill and review once.
    ``work`` gets the executor's messages, over every fill."""
    review, max_fills = _settings(run)
    planner = agent_for(role_agent(run, "planner"))
    executor = agent_for(role_agent(run, "executor", default=run.agent.id))
    reviewer = agent_for(role_agent(run, "reviewer")) if review != "never" else None

    # A tool that writes stays out of it: the data and the answer come from separate runs of the
    # executor, and the second must not do the first one's work again.
    data, least = _data_settings(run)
    checks = data != "never" and all(tool["effects"] != "write" for tool in tools)
    plan, need = (
        await _plan(planner, run.input, tools, least if checks else None) if tools else ([], None)
    )

    reasons: dict[str, str] = {}  # why a gap is said not to matter, by id
    flagged = False
    handed: list[bool] = []  # filled when the executor had to stop early
    # Without a plan there is nothing to cover, so the reviewer looks at the result.
    task, unsettled, plan = run.input, plan is None, plan or []
    prompt = _work_prompt(task, plan)
    if need is not None:
        reader = agent_for(role_agent(run, "reader"))
        runs = {tool["name"] for tool in tools if tool.get("pages")}
        collected = await data_check.collect(
            task, _planned(plan), need,
            lambda text: run_agent_output(
                executor, text, output_type=str, messages=work, hand_in=True, handed=handed
            ),
            lambda text: try_agent(reader, text, role="reader"),
            lambda: tool_calls(work),
            {PAGE, *(tool["name"] for tool in tools if tool["effects"] == "read")},
            lambda: budget_left(DATA_RESERVE_REQUESTS, DATA_RESERVE_SHARE),
            runs, lambda: _sources(tool_calls(work), runs),
        )
        if collected.table is None:  # go on as without the check, with what was found
            prompt = _again_prompt(
                task, plan, tool_calls(work), collected.reply,
                "The previous result is not the answer yet. Long results are cut above: make "
                "those calls again where you need the rest.",
            )
        else:
            unsettled = unsettled or bool(collected.open)
            task = f"{task}\n\n{data_check.block(need, collected)}"
            prompt = _compute_prompt(task, plan, collected.program)
    for left in range(max_fills, -1, -1):
        output = await run_agent_output(
            executor, prompt, messages=work, hand_in=True, handed=handed
        )
        structured = not isinstance(output, str)
        if structured:
            draft = json.dumps(output, ensure_ascii=False)
        else:
            draft, said = _waivers(output) if flagged else (output, {})
            reasons |= said
        calls = tool_calls(work)
        found = gaps(plan, tools, calls)
        waived = {}
        if reviewer is not None:
            waived = {key: f"{text} (reason given: {reasons[key]})"
                      for key, text in found.items() if key in reasons}
        still = {key: text for key, text in found.items() if key not in waived}
        flagged = flagged or bool(found)
        if still and structured and reviewer is not None and not left:
            planned = {key: text for key, text in still.items() if key.startswith("P")}
            waived |= planned
            still = {key: text for key, text in still.items() if key not in planned}
        if still:
            problems = "\n".join(f"- {text}" for text in still.values())
            prompt = _again_prompt(task, plan, calls, draft, _fill_text(still))
            continue
        known = {tool["name"]: tool for tool in tools}
        doubtful = bool(_out_of_order(calls) & set(known)) or any(
            c.outcome == "denied" or _uncertain(c, known) for c in calls
        )
        if reviewer is None or not (
            review == "always" or flagged or doubtful or unsettled or handed or was_cut(calls)
        ):
            return draft
        approved, feedback = parse_verdict(
            await run_agent(
                reviewer, review_prompt(task, draft, evidence(calls), list(waived.values())),
                role="reviewer",
            )
        )
        if approved:
            return draft
        flagged = True
        # The reasons stay: the rejection may be about something else, and the next review sees
        # them again.
        problems = f"- the reviewer rejected the result: {feedback}"
        prompt = _again_prompt(
            task, plan, calls, draft, f"A reviewer rejected the previous result:\n{feedback}"
        )
    raise NotVerified(
        f"result not verified after {max_fills} more attempts:\n{problems[:MAX_REASON_CHARS]}"
    )
