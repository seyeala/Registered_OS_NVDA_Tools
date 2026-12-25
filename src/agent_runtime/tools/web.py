"""Web tools: tool kind ``web`` (ADR-0013). An entry's ``target`` names the operation.

- ``search``: ``search(query, max_results=8)`` asks a search server with SearXNG's JSON interface
  (``GET <url>?q=...&format=json``); ``endpoint_env`` names the env var holding that URL.
- ``open``: ``open_page(url, part=1, find=None)`` returns a web page as Markdown, in parts of
  ``PART_CHARS`` characters, or only the lines around a text. Pydantic AI's ``web_fetch`` tool
  downloads and converts it, and refuses addresses that are not public.

``$AGENT_RT_WEB_CACHE`` may name a directory: a search or page that succeeded is saved there and
read from it from then on, so runs that are compared see the same web. Workers that share it also
share a limit of ``SITE_CALLS`` pages loading from one site at a time. Unset, nothing is saved.

``$AGENT_RT_USER_AGENT`` replaces the name ``web.open`` gives itself to sites. Set it to a name with
a way to reach the operator, as in ``my-agent/1.0 (https://example.org/my-agent)``: some sites want
one, and Wikipedia refuses a program without it.

What these tools return was written by strangers. It is data for the agent, but a model may still
follow instructions in it, so think twice before giving one agent these tools and tools that
write or that read private data.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx2
from pydantic import Field
from pydantic_ai import ModelRetry, ToolFailed
from pydantic_ai.common_tools.web_fetch import WebFetchLocalTool

from agent_runtime.contracts import ConfigError, ToolEntry
from agent_runtime.tools.nvidia_retrieval import tool_name

__all__ = ["AGENT_ENV", "CACHE_ENV", "OPERATIONS", "PART_CHARS", "load", "make_tool"]

CACHE_ENV = "AGENT_RT_WEB_CACHE"
AGENT_ENV = "AGENT_RT_USER_AGENT"
USER_AGENT = "agent-runtime/0.1"
PART_CHARS = 12_000  # characters of a web page one call returns
SNIPPET_CHARS = 400
FIND_MATCHES = 20  # places one ``find`` shows
FIND_CONTEXT = 2  # lines shown before and after each
FIND_LINE_CHARS = 600
FIND_PARTS = 3  # parts of one very long line
TITLE_CHARS = 200
SITE_CALLS = 2  # pages loading from one site at a time, over all workers sharing a cache
SITE_POLL_SECONDS = 0.2
SITE_STALE_SECONDS = 300  # a turn this old belongs to a worker that was killed
MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024

Text = Annotated[str, Field(min_length=1)]


def make_tool(entry: ToolEntry) -> Callable[..., Any]:
    """The tool function of a ``web`` entry. Raises ``ConfigError`` for a bad entry."""
    if entry.target not in OPERATIONS:
        raise ConfigError(
            f"web tool {entry.id!r}: target must be one of {', '.join(OPERATIONS)}, "
            f"not {entry.target!r}"
        )
    if entry.effects != "read":
        raise ConfigError(f"web tool {entry.id!r}: its effects are 'read'")
    if entry.target == "search" and not entry.endpoint_env:
        raise ConfigError(
            f"web tool {entry.id!r} needs endpoint_env (the env var holding the search URL)"
        )
    fn = OPERATIONS[entry.target](entry)
    fn.__name__ = tool_name(entry.id)  # the tool name the model sees
    return fn


def _search(entry: ToolEntry) -> Callable[..., Any]:
    async def search(
        query: Text, max_results: Annotated[int, Field(ge=1, le=20)] = 8
    ) -> list[dict[str, str]]:
        """Search the web. Returns the title, url and a short snippet of each result. Snippets
        can be old or cut off: open the page before relying on a fact.

        Args:
            query: What to search for, a few words as you would type them in a search engine.
            max_results: How many results to return, at most 20.
        """
        url = os.environ.get(entry.endpoint_env or "")
        if not url:
            raise ToolFailed(f"{entry.id}: ${entry.endpoint_env} (the search URL) is not set")

        async def ask() -> list[dict[str, str]]:
            async with httpx2.AsyncClient(timeout=entry.timeout_seconds) as client:
                response = await client.get(
                    httpx2.URL(url).copy_merge_params({"q": query, "format": "json"})
                )
            if response.status_code != 200:
                raise ToolFailed(
                    f"{entry.id}: the search server answered HTTP {response.status_code}"
                )
            data = response.json()
            found = [_result(item) for item in data["results"] if item.get("url")]
            if not found and data.get("unresponsive_engines"):
                raise ToolFailed(f"{entry.id}: no search engine answered; try again")
            return found

        try:
            results = await _saved(["search", query], ask, entry.timeout_seconds)
        except (TimeoutError, httpx2.TimeoutException) as exc:
            raise ToolFailed(f"{entry.id}: no answer in {entry.timeout_seconds} seconds") from exc
        except httpx2.HTTPError as exc:  # its text may hold the server's private address
            raise ToolFailed(
                f"{entry.id}: cannot reach the search server ({type(exc).__name__})"
            ) from exc
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ToolFailed(f"{entry.id}: the search server's answer is not SearXNG's") from exc
        return results[:max_results]

    return search


def _result(item: dict[str, Any]) -> dict[str, str]:
    snippet = " ".join((item.get("content") or "").split())[:SNIPPET_CHARS]
    return {"title": _title(item.get("title")), "url": item["url"], "snippet": snippet}


def _title(text: str | None) -> str:
    return " ".join((text or "").split())[:TITLE_CHARS]


async def load(url: str, seconds: float) -> dict[str, str]:
    """The ``title`` and whole ``text`` of a page, as saved or from the web. Raises
    ``ToolFailed`` when it cannot be had."""

    async def get() -> dict[str, str]:
        fetch = WebFetchLocalTool(
            max_content_length=None,
            allow_local_urls=False,
            timeout=seconds,
            max_download_bytes=MAX_DOWNLOAD_BYTES,
            allowed_domains=None,
            blocked_domains=None,
            headers={"User-Agent": os.environ.get(AGENT_ENV) or USER_AGENT},
        )
        async with _turn(url):
            got = await fetch(url)
        if not isinstance(got, dict):
            raise ToolFailed(f"{url} is not a page of text ({got.media_type})")
        return {"title": _title(got["title"]), "text": got["content"]}

    try:
        return await _saved(["open", url], get, seconds)
    except TimeoutError as exc:
        raise ToolFailed(f"{url}: no answer in {seconds} seconds") from exc
    except ModelRetry as exc:  # a page that cannot be had is a result, not a bad call
        raise ToolFailed(_reason(url, exc)) from exc


def _open(entry: ToolEntry) -> Callable[..., Any]:
    async def open_page(
        url: Text, part: Annotated[int, Field(ge=1)] = 1, find: str | None = None
    ) -> dict[str, Any]:
        """Open a web page (HTML, text or JSON; not PDF) and return its text. A long page comes in
        parts: `parts` says how many, `part` picks one. With `find`, returns only the lines around
        each place that contains the text, from the whole page: the quick way to one fact.

        Args:
            url: The full address, starting with https://.
            part: Which part to return, from 1.
            find: Return only places containing this text (upper and lower case are the same).
        """
        got = await load(url, entry.timeout_seconds)
        text = got["text"]
        parts = max(1, -(-len(text) // PART_CHARS))
        head = {"url": url, "title": got["title"], "parts": parts}
        if find and find.strip():
            return {**head, **_find(text, find.strip())}
        if part > parts:
            raise ToolFailed(f"{url} has only {parts} part(s)")
        return {**head, "part": part, "text": text[(part - 1) * PART_CHARS : part * PART_CHARS]}

    return open_page


@asynccontextmanager
async def _turn(url: str) -> AsyncIterator[None]:
    """Wait until fewer than ``SITE_CALLS`` pages of the site are loading. The turns are files in
    the shared cache; without one there is no limit."""
    folder = os.environ.get(CACHE_ENV)
    if not folder:
        yield
        return
    try:
        Path(folder).mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # its text would show the directory
        raise ToolFailed(f"cannot save to ${CACHE_ENV} ({type(exc).__name__})") from exc
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:  # a bad address: the fetch says so
        host = ""
    site = hashlib.sha256(".".join(host.split(".")[-2:]).encode()).hexdigest()[:16]
    turns = [Path(folder) / f"{site}.{n}.turn" for n in range(SITE_CALLS)]
    while (taken := next((turn for turn in turns if _take(turn)), None)) is None:
        await asyncio.sleep(SITE_POLL_SECONDS)
    try:
        yield
    finally:
        try:
            taken.unlink(missing_ok=True)
        except OSError:
            pass  # it becomes stale


def _take(turn: Path) -> bool:
    try:
        os.close(os.open(turn, os.O_CREAT | os.O_EXCL))
        return True
    except FileExistsError:
        pass
    except PermissionError:  # Windows, while another worker deletes it
        return False
    except OSError as exc:  # its text would show the directory
        raise ToolFailed(f"cannot save to ${CACHE_ENV} ({type(exc).__name__})") from exc
    try:
        if time.time() - turn.stat().st_mtime > SITE_STALE_SECONDS:
            turn.unlink(missing_ok=True)
    except OSError:
        pass
    return False


def _reason(url: str, exc: ModelRetry) -> str:
    """Why a page cannot be had, without the address a name stands for."""
    text = str(exc).split("\n")[0]
    if "is blocked" in text:
        return f"{url}: blocked, because its address is not public"
    if status := re.search(r"'(\d{3} [^']*)'", text):
        return f"{url}: the site answered {status[1]}"
    return text if not text.endswith(": ") else f"{url}: {type(exc.__cause__).__name__}"


_LINK = re.compile(r"!?\[([^\[\]]*)\]\([^()\s]*(?:\([^()\s]*\)[^()\s]*)*(?:\s+\"[^\"]*\")?\)")
_ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>~<&=])")


def _plain(line: str) -> str:
    """The line as a reader sees it: no Markdown links, bold marks, escapes or odd spaces."""
    line = _LINK.sub(r"\1", line).replace("**", "")
    return " ".join(_ESCAPED.sub(r"\1", line).split())


def _find(text: str, wanted: str) -> dict[str, Any]:
    """The lines around each line containing ``wanted``, and how many such lines there are. A long
    line is shown as a reader sees it, and if that is still long, only around each match."""
    lines = text.split("\n")
    needle = re.compile(re.escape(" ".join(wanted.split())), re.IGNORECASE)
    hits = [n for n, line in enumerate(lines) if needle.search(_plain(line)) or needle.search(line)]
    shown: list[str] = []
    last = -1
    for hit in hits[:FIND_MATCHES]:
        for n in range(max(last + 1, hit - FIND_CONTEXT), min(len(lines), hit + FIND_CONTEXT + 1)):
            if shown and n > last + 1:
                shown.append("...")
            shown.append(_short(lines[n], needle))
            last = n
    return {"find": wanted, "matching_lines": len(hits), "text": "\n".join(shown)}


def _short(line: str, needle: re.Pattern[str]) -> str:
    if len(line) <= FIND_LINE_CHARS:
        return line
    plain = _plain(line)
    if len(plain) <= FIND_LINE_CHARS:
        return plain
    source = plain if needle.search(plain) else line
    parts: list[str] = []
    end = 0
    for match in needle.finditer(source):
        if match.start() < end:
            continue  # already in the part before
        start = max(end, match.start() - FIND_LINE_CHARS // 2)
        end = start + FIND_LINE_CHARS
        parts.append(source[start:end])
        if len(parts) == FIND_PARTS:
            break
    return " ... ".join(parts) or source[:FIND_LINE_CHARS]


OPERATIONS: dict[str, Callable[[ToolEntry], Callable[..., Any]]] = {
    "search": _search,
    "open": _open,
}


async def _saved[T](key: list[str], get: Callable[[], Awaitable[T]], seconds: float) -> T:
    """``get()`` within ``seconds``, or its result as saved by an earlier call. A failure is never
    saved. Two workers that miss at once both ask; the first to finish decides what is saved."""
    folder = os.environ.get(CACHE_ENV)
    if not folder:
        async with asyncio.timeout(seconds):
            return await get()
    path = Path(folder) / f"{hashlib.sha256(json.dumps(key).encode()).hexdigest()}.json"
    if not path.exists():
        async with asyncio.timeout(seconds):
            result = await get()
        try:
            _keep(path, {"key": key, "result": result})
        except OSError as exc:  # its text would show the directory
            raise ToolFailed(f"cannot save to ${CACHE_ENV} ({type(exc).__name__})") from exc
    return json.loads(path.read_text(encoding="utf-8"))["result"]


def _keep(path: Path, record: dict[str, Any]) -> None:
    """Write ``record`` to ``path`` in one step, unless another worker did so first."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with open(handle, "w", encoding="utf-8") as f:
            json.dump(record, f)
        try:
            os.link(name, path)  # unlike a rename, keeps a file that is already there
        except FileExistsError:
            pass
        except OSError:  # a file system without hard links
            if not path.exists():
                os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
