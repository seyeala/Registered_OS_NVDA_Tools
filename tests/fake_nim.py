"""An in-process stand-in for NVIDIA's retrieval endpoints (WP16), for offline tests.

``FakeNim`` serves HTTP on 127.0.0.1 and records every request (path, headers, JSON body).
By default it answers like the documented APIs:

- a path ending in ``/embeddings``: one embedding per input, a hashed bag of words, so texts
  that share words are similar. The ``data`` items come back in reverse order, so a client
  must place them by ``index``.
- a path ending in ``/reranking``: one ranking per passage, the logit being the number of
  words shared with the query, sorted by descending logit as NVIDIA documents.

``fake.replies`` holds scripted replies, used first in order; each can be delayed.
The ``nim`` fixture (tests/conftest.py) starts one and points the sample entries' env vars
at it. No test talks to a real endpoint.
"""

from __future__ import annotations

import json
import re
import threading
import zlib
from collections import deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

API_KEY = "test-key-not-a-secret"
EMBED_MODEL = "test/embed-model"
RERANK_MODEL = "test/rerank-model"
EMBED_PATH = "/v1/embeddings"
RERANK_PATH = "/v1/retrieval/test/rerank-model/reranking"
DIMENSIONS = 64

QUESTION = "Which planet is called the red planet?"
PASSAGES = [
    "Bananas are rich in potassium.",
    "Mars is called the red planet because of iron oxide dust.",
    "The Pacific is the largest ocean.",
]
ANSWER = 1  # the index of the passage that answers QUESTION


@dataclass
class Reply:
    status: int = 200
    body: Any = None  # JSON-encoded, unless it is a str (sent as text/html)
    delay: float = 0.0  # seconds to wait before answering


@dataclass
class Request:
    path: str
    headers: dict[str, str]  # lower-case names
    body: Any


@dataclass
class FakeNim:
    base_url: str = ""
    requests: list[Request] = field(default_factory=list)
    replies: deque[Reply] = field(default_factory=deque)
    release: threading.Event = field(default_factory=threading.Event)

    @property
    def embed_url(self) -> str:
        return self.base_url + EMBED_PATH

    @property
    def rerank_url(self) -> str:
        return self.base_url + RERANK_PATH

    def reply(self, path: str, body: Any) -> Reply:
        if self.replies:
            return self.replies.popleft()
        if path.endswith("/embeddings"):
            return Reply(body=embeddings(body))
        if path.endswith("/reranking"):
            return Reply(body=rankings(body))
        return Reply(404, {"detail": "Not Found"})


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", text.lower()))


def vector(text: str) -> list[float]:
    out = [0.0] * DIMENSIONS
    for word in words(text):
        out[zlib.crc32(word.encode()) % DIMENSIONS] += 1.0
    return out


def embeddings(body: dict[str, Any]) -> dict[str, Any]:
    inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
    data = [
        {"object": "embedding", "embedding": vector(text), "index": i}
        for i, text in enumerate(inputs)
    ]
    return {
        "object": "list",
        "data": data[::-1],
        "model": body["model"],
        "usage": {"prompt_tokens": 1, "total_tokens": 1},
    }


def rankings(body: dict[str, Any]) -> dict[str, Any]:
    query = words(body["query"]["text"])
    scored = [
        {"index": i, "logit": float(len(query & words(p["text"])))}
        for i, p in enumerate(body["passages"])
    ]
    scored.sort(key=lambda r: r["logit"], reverse=True)
    return {"rankings": scored, "usage": {"prompt_tokens": 1, "total_tokens": 1}}


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    fake: FakeNim


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_POST(self) -> None:
        fake = self.server.fake
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.loads(raw) if raw else None
        headers = {k.lower(): v for k, v in self.headers.items()}
        fake.requests.append(Request(self.path, headers, body))
        reply = fake.reply(self.path, body)
        if reply.delay:
            fake.release.wait(reply.delay)
        if isinstance(reply.body, str):
            payload, content_type = reply.body.encode(), "text/html"
        else:
            payload, content_type = json.dumps(reply.body).encode(), "application/json"
        try:
            self.send_response(reply.status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except OSError:  # the client gave up (a timeout test)
            pass

    def log_message(self, format: str, *args: Any) -> None:  # keep test output quiet
        pass


class running:
    """Context manager: a ``FakeNim`` serving on a free port of 127.0.0.1."""

    def __enter__(self) -> FakeNim:
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.fake = FakeNim(base_url=f"http://127.0.0.1:{self._server.server_port}")
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        self._thread.start()
        return self._server.fake

    def __exit__(self, *exc: object) -> None:
        self._server.fake.release.set()  # end any delayed reply
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
