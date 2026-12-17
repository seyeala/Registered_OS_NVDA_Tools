"""NVIDIA retrieval endpoints as agent tools (ADR-0009).

Two tool kinds, one tool each:

- ``nvidia-embedding``: ``semantic_search(query, passages, top_k)``. Embeds the query
  (``input_type: query``) and the passages (``input_type: passage``) and returns the passages
  most similar to the query. Raw vectors are of no use to a language model, so the tool
  returns ranked passages, not vectors.
- ``nvidia-rerank``: ``rerank(query, passages, top_n)``. Returns the passages ordered by the
  reranking model's relevance logit.

Request and response shapes follow NVIDIA's API reference (docs.api.nvidia.com/nim/reference,
the ``-infer`` pages of the embedding and reranking models):

- embedding: POST ``{"input": [...], "model", "input_type", "encoding_format": "float",
  "truncate": "END"}`` -> ``{"data": [{"index", "embedding": [float, ...]}, ...], ...}``
- reranking: POST ``{"model", "query": {"text"}, "passages": [{"text"}, ...],
  "truncate": "END"}`` -> ``{"rankings": [{"index", "logit"}, ...], ...}``

The endpoint (the full URL the request is posted to), the model id and the API key come from
the entry's ``endpoint_env``, ``model_env`` and ``credential_ref``: no model, host or path is
named here. They are read when the tool is called, not when it is built, so a worker whose
environment lacks them still starts; only calls of that tool fail. The model sees each tool
under a name made from its entry id, so two entries of one kind can serve one agent.

Every failure the model can act on (an unset variable, an HTTP error, no answer within the
entry's ``timeout_seconds``, an unreachable endpoint, a response that does not have the
documented shape) is raised as ``ToolFailed``: the model gets the message as the tool's result
and the run goes on. Messages never contain the URL or the key.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated, Any

import httpx2
from pydantic import Field
from pydantic_ai import ToolFailed

from agent_runtime.config import resolve_secret
from agent_runtime.contracts import ConfigError, ToolEntry

__all__ = ["Endpoint", "embedding_tool", "endpoint", "env_vars", "rerank_tool", "tool_name"]

# Inputs longer than the model's context are cut at the end instead of rejected. Every
# embedding and reranking model checked accepts "END"; their defaults differ (ADR-0009).
TRUNCATE = "END"
MAX_TOOL_NAME = 64  # the longest function name OpenAI's API accepts
_MAX_DETAIL = 500  # characters of an error body passed on to the model
_DIGITS = 4  # scores are rounded so results stay short in the model's context

Text = Annotated[str, Field(min_length=1)]
Passages = Annotated[list[Text], Field(min_length=1)]
Count = Annotated[int, Field(ge=1)]
Result = list[dict[str, Any]]


@dataclass(frozen=True)
class Endpoint:
    """One entry's endpoint, resolved from the environment each time its tool is called."""

    tool: str  # the tool name the model sees
    url: str
    model: str
    api_key: str | None = field(repr=False)  # never shown in a repr or a log
    timeout_seconds: int


def tool_name(entry_id: str) -> str:
    """The name the model sees: the entry id with each character other than a letter, digit,
    ``_`` or ``-`` replaced by ``_`` (``nvidia.rerank`` -> ``nvidia_rerank``)."""
    name = re.sub(r"[^A-Za-z0-9_-]", "_", entry_id)
    if len(name) > MAX_TOOL_NAME:
        raise ConfigError(
            f"tool {entry_id!r}: id is longer than {MAX_TOOL_NAME} characters, the limit "
            "for a tool name"
        )
    return name


def env_vars(entry: ToolEntry) -> list[str]:
    """The env vars ``entry``'s tool reads when it is called: its ``endpoint_env``, its
    ``model_env`` and, if it has a ``credential_ref``, the variable that names. Reads none of
    them. Raises ``ConfigError`` if the entry lacks ``endpoint_env`` or ``model_env``, or its
    ``credential_ref`` is not ``env://NAME``."""
    where = f"{entry.kind} tool {entry.id!r}"
    if not entry.endpoint_env:
        raise ConfigError(f"{where} needs endpoint_env (the env var holding the endpoint URL)")
    if not entry.model_env:
        raise ConfigError(f"{where} needs model_env (the env var holding the model id)")
    names = [entry.endpoint_env, entry.model_env]
    if entry.credential_ref:
        # The only scheme config.resolve_secret supports.
        scheme, sep, name = entry.credential_ref.partition("://")
        if not sep or scheme != "env" or not name:
            raise ConfigError(
                f"{where}: unsupported credential_ref {entry.credential_ref!r}; "
                "expected 'env://NAME'"
            )
        names.append(name)
    return names


def endpoint(entry: ToolEntry) -> Endpoint:
    """Resolve ``entry``'s URL, model id and key from the environment. Raises ``ConfigError``
    naming what is unset or invalid; a message never contains a variable's value."""
    url_var, model_var = env_vars(entry)[:2]
    url = _env(url_var, "endpoint URL")
    try:
        parsed = httpx2.URL(url)
        valid = parsed.scheme in ("http", "https") and bool(parsed.host)
    except httpx2.InvalidURL:
        valid = False
    if not valid:  # the value is not echoed: it may be a private address
        raise ConfigError(f"{url_var} must be an http(s) URL")
    return Endpoint(
        tool=tool_name(entry.id),
        url=url,
        model=_env(model_var, "model id"),
        api_key=resolve_secret(entry.credential_ref) if entry.credential_ref else None,
        timeout_seconds=entry.timeout_seconds,
    )


def embedding_tool(entry: ToolEntry) -> Callable[..., Awaitable[Result]]:
    """The ``semantic_search`` tool of an ``nvidia-embedding`` entry."""
    name = _check(entry)

    async def semantic_search(query: Text, passages: Passages, top_k: Count = 5) -> Result:
        """Find the passages closest in meaning to a query, using an embedding model.

        Returns up to top_k passages, most similar first, each with its index in `passages`,
        its text and `similarity`: the cosine similarity of the two embeddings (higher is
        closer, at most 1).

        Args:
            query: What to look for, for example a question.
            passages: The texts to search, for example chunks of a document.
            top_k: How many passages to return.
        """
        ep = _resolve(entry, name)

        async def send(client: httpx2.AsyncClient) -> tuple[list[float], list[list[float]]]:
            (query_vector,) = await _embed(client, ep, [query], "query")
            return query_vector, await _embed(client, ep, passages, "passage")

        query_vector, passage_vectors = await _call(ep, send)
        if len(query_vector) != len(passage_vectors[0]):
            raise _malformed(ep, "the query and passage embeddings differ in length")
        scores = [_cosine(ep, query_vector, vector) for vector in passage_vectors]
        best = sorted(range(len(passages)), key=lambda i: scores[i], reverse=True)[:top_k]
        return [
            {"index": i, "similarity": round(scores[i], _DIGITS), "text": passages[i]}
            for i in best
        ]

    return _named(semantic_search, entry, name)


def rerank_tool(entry: ToolEntry) -> Callable[..., Awaitable[Result]]:
    """The ``rerank`` tool of an ``nvidia-rerank`` entry."""
    name = _check(entry)

    async def rerank(query: Text, passages: Passages, top_n: Count = 5) -> Result:
        """Order passages by how relevant they are to a query, using a reranking model.

        More precise than a similarity search, and slower: use it to pick the best few of a
        shortlist. Returns up to top_n passages, most relevant first, each with its index in
        `passages`, its text and `logit`: the model's relevance score. Higher is more
        relevant; it is not a probability and only compares passages of one call.

        Args:
            query: The question or request the passages should answer.
            passages: The candidate texts to order.
            top_n: How many passages to return.
        """
        ep = _resolve(entry, name)
        body = {
            "model": ep.model,
            "query": {"text": query},
            "passages": [{"text": p} for p in passages],
            "truncate": TRUNCATE,
        }
        data = await _call(ep, lambda client: _post(client, ep, body))
        rankings = data.get("rankings")
        if not isinstance(rankings, list) or not rankings:
            raise _malformed(ep, "no 'rankings' list")
        scored: dict[int, float] = {}
        for item in rankings:
            index = item.get("index") if isinstance(item, dict) else None
            logit = item.get("logit") if isinstance(item, dict) else None
            if not _is_index(index, len(passages)) or index in scored:
                raise _malformed(ep, f"ranking index {index!r} is not a passage index, or repeats")
            if not _is_number(logit):
                raise _malformed(ep, f"ranking logit {logit!r} is not a number")
            scored[index] = float(logit)
        best = sorted(scored, key=lambda i: scored[i], reverse=True)[:top_n]
        return [
            {"index": i, "logit": round(scored[i], _DIGITS), "text": passages[i]} for i in best
        ]

    return _named(rerank, entry, name)


# -- helpers -------------------------------------------------------------------------------


def _check(entry: ToolEntry) -> str:
    """The checks that need no environment, run when the tool is built. Returns its name."""
    env_vars(entry)
    return tool_name(entry.id)


def _resolve(entry: ToolEntry, tool: str) -> Endpoint:
    """``endpoint(entry)`` when the tool is called: a configuration error reaches the model."""
    try:
        return endpoint(entry)
    except ConfigError as exc:
        raise ToolFailed(f"{tool}: the tool is not configured: {exc}") from exc


def _env(name: str, what: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise ConfigError(f"environment variable {name!r} ({what}) is not set")
    return value


def _named[F: Callable[..., Any]](fn: F, entry: ToolEntry, tool: str) -> F:
    fn.__name__ = tool  # the tool name the model sees
    # A durable engine names the checkpointed step after the function's qualified name, so
    # each entry gets its own step name, stable as long as the entry id is.
    fn.__qualname__ = f"{entry.kind}[{entry.id}]"
    return fn


async def _call[T](ep: Endpoint, send: Callable[[httpx2.AsyncClient], Awaitable[T]]) -> T:
    """Run ``send`` with a client, within the entry's ``timeout_seconds`` for all requests."""
    try:
        async with asyncio.timeout(ep.timeout_seconds):
            async with httpx2.AsyncClient(timeout=ep.timeout_seconds) as client:
                return await send(client)
    except (TimeoutError, httpx2.TimeoutException) as exc:
        raise ToolFailed(
            f"{ep.tool}: the endpoint did not answer within {ep.timeout_seconds} seconds"
        ) from exc


async def _post(client: httpx2.AsyncClient, ep: Endpoint, body: dict[str, Any]) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if ep.api_key:
        headers["Authorization"] = f"Bearer {ep.api_key}"
    try:
        response = await client.post(ep.url, json=body, headers=headers)
    except httpx2.TimeoutException:
        raise  # _call reports it with the time limit
    except (httpx2.HTTPError, httpx2.InvalidURL) as exc:
        raise ToolFailed(f"{ep.tool}: could not reach the endpoint ({type(exc).__name__})") from exc
    if response.status_code != 200:
        status = f"HTTP {response.status_code} {response.reason_phrase}".rstrip()
        raise ToolFailed(f"{ep.tool}: the endpoint answered {status}: {_error_detail(response)}")
    try:
        data = response.json()
    except ValueError as exc:
        raise _malformed(ep, "the body is not JSON") from exc
    if not isinstance(data, dict):
        raise _malformed(ep, "the body is not a JSON object")
    return data


async def _embed(
    client: httpx2.AsyncClient, ep: Endpoint, texts: list[str], input_type: str
) -> list[list[float]]:
    body = {
        "input": texts,
        "model": ep.model,
        "input_type": input_type,
        "encoding_format": "float",
        "truncate": TRUNCATE,
    }
    data = await _post(client, ep, body)
    items = data.get("data")
    if not isinstance(items, list) or len(items) != len(texts):
        count = len(items) if isinstance(items, list) else "no"
        raise _malformed(ep, f"{count} embeddings in 'data' for {len(texts)} inputs")
    vectors: dict[int, list[float]] = {}
    for item in items:
        index = item.get("index") if isinstance(item, dict) else None
        vector = item.get("embedding") if isinstance(item, dict) else None
        if not _is_index(index, len(texts)) or index in vectors:
            raise _malformed(ep, f"embedding index {index!r} is not an input index, or repeats")
        if not isinstance(vector, list) or not vector or not all(map(_is_number, vector)):
            raise _malformed(ep, "an embedding is not a list of numbers")
        vectors[index] = [float(x) for x in vector]
    if len({len(v) for v in vectors.values()}) != 1:
        raise _malformed(ep, "the embeddings differ in length")
    return [vectors[i] for i in range(len(texts))]


def _cosine(ep: Endpoint, a: list[float], b: list[float]) -> float:
    norms = math.hypot(*a) * math.hypot(*b)
    if norms == 0:
        raise _malformed(ep, "an embedding is all zeros")
    return math.sumprod(a, b) / norms


def _is_index(value: object, count: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < count


def _is_number(value: object) -> bool:
    return (
        isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    )


def _malformed(ep: Endpoint, problem: str) -> ToolFailed:
    return ToolFailed(
        f"{ep.tool}: the endpoint's response does not have the documented shape: {_clip(problem)}"
    )


def _error_detail(response: httpx2.Response) -> str:
    """The error message of an error response, as far as one can be found.

    Shapes in NVIDIA's API reference: ``{"detail": [{"loc", "msg", "type"}]}`` (422),
    ``{"detail": str, "type"}`` (402), ``{"object", "message", "detail": {...}, "type"}``
    (400); problem details (``title``, ``detail``) and OpenAI-style ``{"error": {"message"}}``
    are read as well. Anything else is passed on as text.
    """
    try:
        body = response.json()
    except ValueError:
        return _clip(response.text) or "(empty body)"
    if isinstance(body, dict):
        detail = body.get("detail")
        if isinstance(detail, list) and detail:
            return _clip("; ".join(_validation_error(item) for item in detail))
        error = body.get("error")
        for value in (detail, body.get("message"), body.get("title"), error):
            if isinstance(value, str) and value:
                return _clip(value)
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return _clip(error["message"])
    return _clip(json.dumps(body))


def _validation_error(item: object) -> str:
    if not isinstance(item, dict):
        return str(item)
    loc = ".".join(str(part) for part in item.get("loc") or [])
    msg = str(item.get("msg", item))
    return f"{loc}: {msg}" if loc else msg


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _MAX_DETAIL else text[: _MAX_DETAIL - 3] + "..."
