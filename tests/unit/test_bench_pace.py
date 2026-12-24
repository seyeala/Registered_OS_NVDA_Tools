"""The shared request queue of the benchmarks (bench/pace.py), against a server on this machine."""

from __future__ import annotations

import importlib.util
import json
import threading
import time
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path

import pytest

FILE = Path(__file__).resolve().parents[2] / "bench/pace.py"
spec = importlib.util.spec_from_file_location("bench_pace", FILE)
assert spec is not None and spec.loader is not None
pace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pace)


@pytest.fixture
def endpoint() -> Iterator[tuple[str, list[tuple[float, str, str]]]]:
    """An endpoint that refuses its second request, and what it was sent."""
    seen: list[tuple[float, str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            seen.append((time.monotonic(), self.path, self.headers["Authorization"]))
            self.send_response(429 if len(seen) == 2 else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", seen
    server.shutdown()


def test_the_wait_doubles_until_an_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [100.0]
    monkeypatch.setattr(pace.time, "monotonic", lambda: now[0])
    queue = pace.Pace(per_minute=60, pause=75)
    waits = []
    for _ in range(4):
        queue.hold()
        queue.hold()  # another request that was already under way
        waits.append(queue.next - now[0])
        now[0] = queue.next
    assert waits == [15, 30, 60, 75] and queue.refused == 8
    queue.answered()
    queue.hold()
    assert queue.next - now[0] == 15


def test_requests_are_spaced_and_a_refusal_holds_all(
    endpoint: tuple[str, list[tuple[float, str, str]]], capsys: pytest.CaptureFixture[str]
) -> None:
    url, seen = endpoint
    server = pace.serve(url, 0, pace.Pace(per_minute=1200, pause=0.4), 5, 5)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(n: int) -> int:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/chat/completions",
            json.dumps({"secret text": n}).encode(), {"Authorization": "Bearer key"},
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as got:
            return json.load(got)["secret text"]

    with ThreadPoolExecutor(5) as pool:
        assert list(pool.map(ask, range(5))) == list(range(5))
    server.shutdown()
    times = [when for when, _, _ in seen]
    assert len(seen) == 6 and {row[1:] for row in seen} == {("/v1/chat/completions", "Bearer key")}
    waits = [b - a for a, b in pairwise(times)]
    assert min(waits) >= 0.04 and max(waits) >= 0.3
    printed = capsys.readouterr().out
    assert "secret" not in printed and "key" not in printed and "refused=1" in printed
