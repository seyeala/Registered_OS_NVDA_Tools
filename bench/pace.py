"""One queue for the model requests of several benchmark processes, for an endpoint that limits
requests per minute. Such an endpoint goes on refusing while refused requests are repeated, so
processes that each retry by themselves keep each other out.

    uv run python bench/pace.py https://endpoint.example/v1 --port 18900 --per-minute 25

Point the provider's base URL at http://127.0.0.1:18900 instead. Requests leave evenly spaced. After
a refusal (HTTP 429) all of them wait, and the refused one is sent again; the caller only sees its
answer. It listens on this machine alone, forwards the caller's key and keeps or prints neither keys
nor texts."""

from __future__ import annotations

import argparse
import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PASSED = ("authorization", "content-type", "accept")


class Pace:
    def __init__(self, per_minute: float, pause: float, first_pause: float = 15) -> None:
        self.gap, self.pause = 60 / per_minute, pause
        self.first = self.wait = min(first_pause, pause)
        self.lock, self.next, self.held = threading.Lock(), 0.0, 0.0
        self.sent = self.refused = self.open = 0  # open: under way at the endpoint

    def turn(self) -> None:
        """Wait for this request's turn."""
        while True:
            with self.lock:
                wait = self.next - time.monotonic()
                if wait <= 0:
                    self.next = time.monotonic() + self.gap
                    self.sent += 1
                    return
            time.sleep(min(wait, 1))

    def hold(self) -> None:
        """The endpoint refused: nobody asks again for a while, and for twice as long, up to
        ``pause``, each time it refuses again."""
        with self.lock:
            self.refused += 1
            if time.monotonic() < self.held:  # sent before the others stopped
                return
            self.held = time.monotonic() + self.wait
            self.next = max(self.next, self.held)
            self.wait = min(2 * self.wait, self.pause)

    def answered(self) -> None:
        with self.lock:
            if time.monotonic() >= self.held:
                self.wait = self.first


def reason(text: bytes) -> str:
    """The endpoint's own words for a refusal, and nothing else of its answer."""
    try:
        data = json.loads(text)
    except ValueError:
        return "no reason"
    found = [data.get(key) for key in ("title", "detail")] if isinstance(data, dict) else []
    return " / ".join(str(part)[:120] for part in found if part) or "no reason"


def serve(
    upstream: str, port: int, pace: Pace, timeout: float, give_up: float
) -> ThreadingHTTPServer:
    to = urlsplit(upstream)
    connect = http.client.HTTPSConnection if to.scheme == "https" else http.client.HTTPConnection

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k: v for k, v in self.headers.items() if k.lower() in PASSED}
            started = time.monotonic()
            while True:
                pace.turn()
                pace.open += 1
                asked = time.monotonic()
                link = connect(to.netloc, timeout=timeout)
                try:
                    link.request("POST", to.path.rstrip("/") + self.path, body, headers)
                    answer = link.getresponse()
                    status, kind = answer.status, answer.getheader("Content-Type")
                    if status == 200:
                        pace.answered()
                    if "event-stream" in (kind or ""):
                        self.stream(answer, started, asked)
                        return
                    text = answer.read()
                except (OSError, http.client.HTTPException) as exc:
                    status, kind = 504, "application/json"
                    text = f'{{"error": "{type(exc).__name__}"}}'.encode()
                finally:
                    pace.open -= 1
                    link.close()
                if status == 429:
                    print(f"{time.strftime('%H:%M:%S')} refused, {pace.open} others under way, "
                          f"retry-after={answer.getheader('Retry-After')}: "
                          f"{reason(text)}", flush=True)
                if status != 429 or time.monotonic() - started > give_up:
                    break
                pace.hold()
            took = time.monotonic() - started
            print(f"{time.strftime('%H:%M:%S')} {status} {took:.0f}s sent={pace.sent} "
                  f"refused={pace.refused}", flush=True)
            try:
                self.send_response(status)
                self.send_header("Content-Type", kind or "application/json")
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)
            except OSError:  # the caller has gone
                pass

        def stream(
            self, answer: http.client.HTTPResponse, started: float, asked: float
        ) -> None:
            """Pass on a streamed answer as it arrives. The end of the connection ends it; the
            caller sees by the text itself whether it is whole."""
            self.send_response(answer.status)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            end = "streamed"
            try:
                while piece := answer.read1(65536):
                    self.wfile.write(piece)
                    self.wfile.flush()
            except (OSError, http.client.HTTPException) as exc:
                end = type(exc).__name__
            now = time.monotonic()
            print(f"{time.strftime('%H:%M:%S')} {answer.status} {now - started:.0f}s {end} "
                  f"sent={pace.sent} refused={pace.refused} "
                  f"answered in {now - asked:.0f}s, {pace.open - 1} others under way", flush=True)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream")
    parser.add_argument("--port", type=int, default=18900)
    parser.add_argument("--per-minute", type=float, default=25)
    parser.add_argument("--pause", type=float, default=75,
                        help="the longest wait after a refusal, in seconds")
    parser.add_argument("--first-pause", type=float, default=15,
                        help="the first wait after a refusal; it doubles up to --pause")
    parser.add_argument("--timeout", type=float, default=1150, help="seconds for one answer")
    parser.add_argument("--give-up", type=float, default=900, help="seconds of refusals")
    args = parser.parse_args()
    serve(
        args.upstream, args.port, Pace(args.per_minute, args.pause, args.first_pause),
        args.timeout, args.give_up
    ).serve_forever()


if __name__ == "__main__":
    main()
