"""Tool kinds ``web`` and ``python-sandbox`` (ADR-0013), without network or Docker."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic_ai import BinaryContent, ModelRetry, ToolFailed

from agent_runtime.contracts import ConfigError, ToolEntry
from agent_runtime.tools import sandbox, web

URL = "http://search.invalid/search"


def entry(target: str | None, kind: str = "web", **more: Any) -> ToolEntry:
    effects = "read" if kind == "web" else "execute"
    fields = {"id": "t.tool", "effects": effects, "timeout_seconds": 5, **more}
    return ToolEntry(kind=kind, target=target, **fields)


@pytest.fixture
def search(monkeypatch: pytest.MonkeyPatch) -> Any:
    """``search(answer)``: the search tool on a server that gives ``answer``, and its requests."""
    seen: list[httpx2.Request] = []
    client = httpx2.AsyncClient

    def make(answer: Any, status: int = 200) -> tuple[Any, list[httpx2.Request]]:
        def reply(request: httpx2.Request) -> httpx2.Response:
            seen.append(request)
            if isinstance(answer, Exception):
                raise answer
            return httpx2.Response(status, json=answer)

        monkeypatch.setenv("T_SEARCH", URL)
        transport = httpx2.MockTransport(reply)
        monkeypatch.setattr(web.httpx2, "AsyncClient", lambda **kw: client(transport=transport))
        return web.make_tool(entry("search", endpoint_env="T_SEARCH")), seen

    return make


@pytest.fixture
def page(monkeypatch: pytest.MonkeyPatch) -> Any:
    """``page(content)``: the open tool on a web where every url has ``content``, and the urls."""
    seen: list[str] = []

    def make(content: Any) -> tuple[Any, list[str]]:
        async def fetch(self: Any, url: str) -> Any:
            seen.append(url)
            if isinstance(content, Exception):
                raise content
            if isinstance(content, str):
                return {"url": url, "title": "A page", "content": content}
            return content

        monkeypatch.setattr(web.WebFetchLocalTool, "__call__", fetch)
        return web.make_tool(entry("open")), seen

    return make


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(web.CACHE_ENV, raising=False)


# -- search --------------------------------------------------------------------------------------

HIT = {"title": "One", "url": "https://one.example", "content": "a \n b " + "x" * 900, "score": 1}


async def test_search_returns_title_url_and_a_short_snippet(search: Any) -> None:
    tool, seen = search({"results": [HIT, {"url": "https://two.example"}, {"title": "no url"}]})
    first, second = await tool("cats & dogs")
    assert dict(seen[0].url.params) == {"q": "cats & dogs", "format": "json"}
    assert (first["title"], first["url"]) == ("One", "https://one.example")
    assert first["snippet"].startswith("a b xxx") and len(first["snippet"]) == web.SNIPPET_CHARS
    assert second == {"title": "", "url": "https://two.example", "snippet": ""}
    assert len(await tool("cats", max_results=1)) == 1


@pytest.mark.parametrize(
    "answer,status,says",
    [
        ({}, 429, "HTTP 429"),
        ({"nope": 1}, 200, "not SearXNG's"),
        ({"results": [], "unresponsive_engines": [["x", "CAPTCHA"]]}, 200, "no search engine"),
        (httpx2.ConnectError("to 10.1.2.3 refused"), 200, "ConnectError"),
    ],
)
async def test_a_failed_search_is_told_to_the_model(
    search: Any, answer: Any, status: int, says: str
) -> None:
    tool, _ = search(answer, status)
    with pytest.raises(ToolFailed, match=says) as failed:
        await tool("q")
    assert "10.1.2.3" not in str(failed.value) and "invalid" not in str(failed.value)


async def test_search_without_its_url_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("T_SEARCH", raising=False)
    with pytest.raises(ToolFailed, match=r"\$T_SEARCH"):
        await web.make_tool(entry("search", endpoint_env="T_SEARCH"))("q")


# -- open ----------------------------------------------------------------------------------------


async def test_a_long_page_comes_in_parts(page: Any) -> None:
    text = "a" * web.PART_CHARS + "b" * 5
    tool, _ = page(text)
    one, two = await tool("https://x.example"), await tool("https://x.example", part=2)
    assert (one["part"], one["parts"], two["part"]) == (1, 2, 2)
    assert one["text"] + two["text"] == text
    with pytest.raises(ToolFailed, match="only 2 part"):
        await tool("https://x.example", part=3)


async def test_find_shows_the_lines_around_each_place(page: Any) -> None:
    lines = [f"line {n}" for n in range(100)]
    lines[10], lines[12], lines[80] = "the Needle", "needle too", "z" * 5000 + "NEEDLE"
    tool, _ = page("\n".join(lines))
    got = await tool("https://x.example", find=" needle ")
    assert got["matching_lines"] == 3
    shown = got["text"].split("\n")
    assert shown[:7] == ["line 8", "line 9", "the Needle", "line 11", "needle too", "line 13",
                         "line 14"]
    assert shown[7] == "..." and "NEEDLE" in shown[10]
    assert max(map(len, shown)) <= web.FIND_LINE_CHARS
    assert (await tool("https://x.example", find="absent"))["matching_lines"] == 0
    assert (await tool("https://x.example", find=" "))["part"] == 1


async def test_find_sees_what_a_reader_sees(page: Any) -> None:
    text = "It is 5\xa0km long\nuse max\\_length\nin [New York](https://ny.example/a_(b)) **City**"
    tool, _ = page(text)
    for wanted in ("5 km", "max_length", "new york city", "ny.example"):
        assert (await tool("https://x.example", find=wanted))["matching_lines"] == 1, wanted
    row = "| " + " | ".join(f"[{n}](https://x.example/{'long' * 20}/{n})" for n in range(40)) + " |"
    tool, _ = page(row)
    assert (await tool("https://x.example", find="7 | 8"))["text"] == "| " + " | ".join(
        map(str, range(40))
    ) + " |"
    tool, _ = page("needle one " + "a " * 900 + "needle two" + " b" * 900)
    shown = (await tool("https://x.example", find="needle"))["text"]
    assert "needle one" in shown and "needle two" in shown and len(shown) < 2000


async def test_a_long_title_is_cut(page: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fetch(self: Any, url: str) -> Any:
        return {"url": url, "title": "T " * 9000, "content": "x"}

    monkeypatch.setattr(web.WebFetchLocalTool, "__call__", fetch)
    got = await web.make_tool(entry("open"))("https://x.example")
    assert len(got["title"]) == web.TITLE_CHARS


@pytest.mark.parametrize(
    "content,says",
    [
        (ModelRetry("Failed to fetch: 404"), "404"),
        (BinaryContent(b"%PDF", media_type="application/pdf"), "application/pdf"),
    ],
)
async def test_a_page_that_cannot_be_read(page: Any, content: Any, says: str) -> None:
    tool, _ = page(content)
    with pytest.raises(ToolFailed, match=says):
        await tool("https://x.example")


async def test_it_gives_sites_a_name(page: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    names: list[str] = []

    async def fetch(self: Any, url: str) -> Any:
        names.append(self.headers["User-Agent"])
        return {"url": url, "title": "", "content": ""}

    monkeypatch.setattr(web.WebFetchLocalTool, "__call__", fetch)
    monkeypatch.delenv(web.AGENT_ENV, raising=False)
    await web.make_tool(entry("open"))("https://x.example")
    monkeypatch.setenv(web.AGENT_ENV, "ours/1 (mail@x.example)")
    await web.make_tool(entry("open"))("https://x.example")
    assert names == [web.USER_AGENT, "ours/1 (mail@x.example)"]


async def test_private_addresses_are_refused() -> None:
    with pytest.raises(ToolFailed, match="blocked"):
        await web.make_tool(entry("open"))("http://127.0.0.1:1/")


# -- the saved web -------------------------------------------------------------------------------


async def test_workers_that_share_a_cache_share_a_limit_per_site(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(web, "SITE_POLL_SECONDS", 0.001)
    loading: list[str] = []
    most = {"a.example": 0, "b.example": 0}

    async def load(url: str) -> None:
        site = url.split("/")[2].removeprefix("www.")
        async with web._turn(url):
            loading.append(site)
            most[site] = max(most[site], loading.count(site))
            await asyncio.sleep(0.01)
            loading.remove(site)

    urls = [f"https://{h}/{n}" for n in range(4) for h in ("a.example", "www.a.example")]
    monkeypatch.setenv(web.CACHE_ENV, str(tmp_path))
    await asyncio.gather(*(load(url) for url in [*urls, "https://b.example/"]))
    assert most == {"a.example": web.SITE_CALLS, "b.example": 1}
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(RuntimeError):  # a page that fails gives its turn back
        async with web._turn(urls[0]):
            raise RuntimeError
    assert list(tmp_path.iterdir()) == []


async def test_the_turn_of_a_killed_worker_ends(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(web, "SITE_POLL_SECONDS", 0.001)
    monkeypatch.setattr(web, "SITE_CALLS", 1)
    monkeypatch.setenv(web.CACHE_ENV, str(tmp_path))
    left = web._turn("https://a.example/")
    await left.__aenter__()
    (turn,) = tmp_path.iterdir()
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05), web._turn("https://a.example/"):
            pass
    old = turn.stat().st_mtime - web.SITE_STALE_SECONDS - 1
    os.utime(turn, (old, old))
    async with asyncio.timeout(5), web._turn("https://a.example/"):
        pass


async def test_the_cache_gives_every_run_the_same_web(
    search: Any, page: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(web.CACHE_ENV, str(tmp_path / "cache"))
    tool, asked = search({"results": [HIT, {**HIT, "title": "Two"}]})
    assert [r["title"] for r in await tool("q", max_results=1)] == ["One"]
    assert [r["title"] for r in await tool("q")] == ["One", "Two"]  # what was cut off is saved
    await tool("other")
    assert len(asked) == 2

    opened, urls = page("é\nfound it")
    await opened("https://x.example")
    assert (await opened("https://x.example", find="found"))["matching_lines"] == 1
    assert (await opened("https://x.example"))["text"] == "é\nfound it"
    assert urls == ["https://x.example"]
    files = list((tmp_path / "cache").iterdir())
    assert len(files) == 3 and all(f.suffix == ".json" for f in files)
    assert ["open", "https://x.example"] in [json.loads(f.read_bytes())["key"] for f in files]


async def test_a_folder_that_cannot_be_used_is_not_shown(
    page: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "file").write_text("")
    monkeypatch.setenv(web.CACHE_ENV, str(tmp_path / "file"))
    tool, _ = page("text")
    with pytest.raises(ToolFailed, match=web.CACHE_ENV) as failed:
        await tool("https://x.example")
    assert str(tmp_path) not in str(failed.value)


async def test_without_hard_links_it_still_saves(
    page: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any) -> None:
        raise PermissionError

    monkeypatch.setattr(web.os, "link", refuse)
    monkeypatch.setenv(web.CACHE_ENV, str(tmp_path))
    tool, urls = page("text")
    await tool("https://x.example")
    assert (await tool("https://x.example"))["text"] == "text"
    assert len(urls) == 1 and [f.suffix for f in tmp_path.iterdir()] == [".json"]


async def test_a_failure_is_not_saved(
    page: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(web.CACHE_ENV, str(tmp_path))
    broken, _ = page(ModelRetry("503"))
    with pytest.raises(ToolFailed):
        await broken("https://x.example")
    works, _ = page("text")
    assert (await works("https://x.example"))["text"] == "text"


# -- the sandbox ---------------------------------------------------------------------------------

# Stands in for Docker: records its arguments, then runs the program part of a ``run`` here.
FAKE = """
import json, os, subprocess, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(args) + "\\n")
if args[0] == "version":
    sys.exit(1 if os.environ.get("FAKE_STATUS") else 0)
if args[0] == "run":
    if os.environ.get("FAKE_HANG"):
        import time
        time.sleep(20)
    if os.environ.get("FAKE_STATUS"):
        print("docker: cannot find /home/someone/docker.sock", file=sys.stderr)
        sys.exit(int(os.environ["FAKE_STATUS"]))
    code = subprocess.run([sys.executable, *args[args.index("python") + 1:]]).returncode
    sys.exit(code)
"""


@pytest.fixture
def docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    script, log = tmp_path / "docker.py", tmp_path / "log"
    script.write_text(FAKE)
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv(sandbox.DOCKER_ENV, f"'{sys.executable}' '{script}'")
    return lambda: [json.loads(line) for line in log.read_text().splitlines()]


BOX = entry("python:test", kind="python-sandbox")


async def test_code_runs_in_a_locked_container(docker: Any) -> None:
    result = await sandbox.make_tool(BOX)("print('é', 6 * 7)")
    assert result == {"exit_code": 0, "stdout": "é 42\n", "stderr": ""}
    (args,) = docker()
    image = args.index("python:test")
    assert args[0] == "run" and "--rm" in args[:image]
    assert set(sandbox.LIMITS) <= set(args[:image])
    assert not [a for a in args if a.startswith(("-v", "--volume", "--mount", "-e "))]
    assert "--privileged" not in args
    given = [a for a in args if a.startswith("--env")]
    assert "--env=https_proxy=" in given and all(a.endswith("=") for a in given)  # only emptied
    assert args[image + 1 : image + 5] == ["timeout", "-s", "KILL", "5"]


def test_the_limits_that_make_it_safe() -> None:
    assert {"--network=none", "--read-only", "--cap-drop=ALL", "--user=65534:65534",
            "--security-opt=no-new-privileges", "--pids-limit=64"} <= set(sandbox.LIMITS)


async def test_a_program_gets_whole_pages(
    docker: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    long = "é'\"\\\n" * 20_000

    async def load(url: str, seconds: float) -> dict[str, str]:
        if url == "https://gone.example":
            raise ToolFailed(f"{url}: gone")
        return {"title": "T", "text": long + url}

    monkeypatch.setattr(web, "load", load)
    tool = sandbox.make_tool(entry("python:test", kind="python-sandbox", pages=True))
    urls = ["https://a.example", "https://b.example"]
    result = await tool("print([(len(p), p[:4], p[-9:]) for p in PAGES])", urls)
    assert result["stdout"] == f"{[(len(long + u), long[:4], u[-9:]) for u in urls]}\n"
    assert (await tool("print('PAGES' in globals())"))["stdout"] == "False\n"
    lines = await tool("from __future__ import annotations\n\nboom", urls)
    assert "line 3" in lines["stderr"] and "boom" in lines["stderr"]
    with pytest.raises(ToolFailed, match="gone"):
        await tool("print(1)", ["https://gone.example"])


async def test_an_error_in_the_code_is_a_result(docker: Any) -> None:
    result = await sandbox.make_tool(BOX)("import sys\nprint('a')\nsys.exit(3)")
    assert (result["exit_code"], result["stdout"]) == (3, "a\n")
    for status in (1, 127):
        code = f"import sys\nprint('mine', file=sys.stderr)\nsys.exit({status})"
        result = await sandbox.make_tool(BOX)(code)
        assert (result["exit_code"], result["stderr"]) == (status, "mine\n")


async def test_a_killed_program_says_why(docker: Any) -> None:
    result = await sandbox.make_tool(BOX)("import sys\nsys.exit(137)")
    assert result["exit_code"] == 137 and "longer than 5 seconds" in result["note"]


async def test_long_output_keeps_its_start_and_end(docker: Any) -> None:
    result = await sandbox.make_tool(BOX)("print('first', 'x' * 300_000, 'last')")
    out = result["stdout"]
    assert out.startswith("first x") and out.endswith("x last\n") and "output cut" in out
    assert len(out) < sandbox.MAX_OUTPUT_CHARS + 100


async def test_docker_problems_do_not_show_the_host(
    docker: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    for status in ("125", "1"):  # no such image; no Docker service
        monkeypatch.setenv("FAKE_STATUS", status)
        with pytest.raises(ToolFailed, match="is Docker running") as failed:
            await sandbox.make_tool(BOX)("print(1)")
        assert "someone" not in str(failed.value)
    monkeypatch.setenv(sandbox.DOCKER_ENV, "docker '")
    with pytest.raises(ToolFailed, match="not a valid command"):
        await sandbox.make_tool(BOX)("print(1)")
    monkeypatch.setenv(sandbox.DOCKER_ENV, "no-such-program-here")
    with pytest.raises(ToolFailed, match="cannot start Docker"):
        await sandbox.make_tool(BOX)("print(1)")


async def test_a_docker_that_hangs_is_given_up(
    docker: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sandbox, "START_SECONDS", 0.5)
    monkeypatch.setenv("FAKE_HANG", "1")
    box = entry("python:test", kind="python-sandbox", timeout_seconds=1)
    with pytest.raises(ToolFailed, match="did not answer in time"):
        await sandbox.make_tool(box)("print(1)")
    run, stop = docker()
    assert stop == ["rm", "-f", next(a for a in run if a.startswith("--name=")).split("=")[1]]


# -- entries -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad,says",
    [
        (entry("browse"), "target must be one of"),
        (entry("search"), "needs endpoint_env"),
        (entry("open", effects="write"), "effects are 'read'"),
        (entry(None, kind="python-sandbox"), "the Docker image"),
        (entry("--privileged", kind="python-sandbox"), "the Docker image"),
        (entry("an image", kind="python-sandbox"), "the Docker image"),
        (entry("python:test", kind="python-sandbox", effects="read"), "effects are 'execute'"),
        (entry("python:test", kind="python-sandbox", timeout_seconds=0), "1 or more"),
    ],
)
def test_a_bad_entry_is_refused(bad: ToolEntry, says: str) -> None:
    make = web.make_tool if bad.kind == "web" else sandbox.make_tool
    with pytest.raises(ConfigError, match=says):
        make(bad)


def test_the_sample_config_has_the_three_tools() -> None:
    from agent_runtime import config

    tools = config.load(Path(__file__).resolve().parents[2] / "config").tools
    assert web.make_tool(tools["web.search"]).__name__ == "web_search"
    assert web.make_tool(tools["web.open"]).__name__ == "web_open"
    assert sandbox.make_tool(tools["code.run_python"]).__name__ == "code_run_python"
