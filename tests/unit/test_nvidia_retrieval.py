"""WP16: NVIDIA embedding and rerank endpoints as registry tools (ADR-0009).

Offline contract tests against an in-process fake endpoint (tests/fake_nim.py): the request
each tool sends (URL path, headers, JSON body per NVIDIA's API reference), how it reads the
response, and how errors, timeouts and malformed responses reach the model; and the live-check
script, scripts/smoke_nvidia_retrieval.py, run against the fake. No test talks to a real
endpoint.
"""

from __future__ import annotations

import importlib.util
import math
import socket
import time
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

import pytest
from pydantic_ai import Agent, DeferredToolRequests, ToolFailed
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset

from agent_runtime import agents, tools
from agent_runtime.contracts import ConfigError, RuntimeConfig, ToolEntry
from agent_runtime.tools import nvidia_retrieval
from tests.conftest import FakeEngine
from tests.fake_nim import (
    ANSWER,
    API_KEY,
    EMBED_MODEL,
    EMBED_PATH,
    PASSAGES,
    QUESTION,
    RERANK_MODEL,
    RERANK_PATH,
    FakeNim,
    Reply,
    vector,
)

EMBED = "nvidia.semantic_search"
RERANK = "nvidia.rerank"
ENV_VARS = (
    "NVIDIA_EMBED_URL",
    "NVIDIA_EMBED_MODEL",
    "NVIDIA_RERANK_URL",
    "NVIDIA_RERANK_MODEL",
    "NVIDIA_API_KEY",
)
NOT_THE_DOCUMENTED_SHAPE = "response does not have the documented shape"
NOT_ENABLED = [s for s in get_args(ToolEntry.model_fields["status"].annotation) if s != "enabled"]


@pytest.fixture
def enabled(sample_config: RuntimeConfig) -> RuntimeConfig:
    """The sample configuration with both NVIDIA entries enabled."""
    for tool_id in (EMBED, RERANK):
        entry = sample_config.tools[tool_id]
        sample_config.tools[tool_id] = entry.model_copy(update={"status": "enabled"})
    return sample_config


def toolsets(cfg: RuntimeConfig, engine: FakeEngine) -> dict[str, FunctionToolset[Any]]:
    built = tools.build_toolsets(cfg.agents["demo.researcher"], cfg, engine.checkpoint)
    assert all(isinstance(ts, FunctionToolset) for ts in built)
    return {ts.id: ts for ts in built}  # type: ignore[misc]


def tool_function(cfg: RuntimeConfig, tool_id: str) -> Any:
    (tool,) = toolsets(cfg, FakeEngine())[tool_id].tools.values()
    return tool.function


async def call(cfg: RuntimeConfig, tool_id: str, **args: Any) -> Any:
    query = args.pop("query", QUESTION)
    passages = args.pop("passages", PASSAGES)
    return await tool_function(cfg, tool_id)(query=query, passages=passages, **args)


def cosine(a: list[float], b: list[float]) -> float:
    return math.sumprod(a, b) / (math.hypot(*a) * math.hypot(*b))


# -- registration --------------------------------------------------------------------------


def test_sample_entries_are_registered(sample_config: RuntimeConfig) -> None:
    expected = {
        EMBED: ("nvidia-embedding", "NVIDIA_EMBED_URL", "NVIDIA_EMBED_MODEL"),
        RERANK: ("nvidia-rerank", "NVIDIA_RERANK_URL", "NVIDIA_RERANK_MODEL"),
    }
    for tool_id, (kind, url_env, model_env) in expected.items():
        entry = sample_config.tools[tool_id]
        assert (entry.kind, entry.endpoint_env, entry.model_env) == (kind, url_env, model_env)
        assert entry.credential_ref == "env://NVIDIA_API_KEY"
        assert (entry.effects, entry.approval) == ("read", "never")
    assert sample_config.agents["demo.researcher"].tools == [EMBED, RERANK]


@pytest.mark.parametrize("status", NOT_ENABLED)
def test_entries_are_not_loaded_while_not_enabled(
    sample_config: RuntimeConfig, fake_engine: FakeEngine, status: str
) -> None:
    """Whatever status the shipped entries have: the test sets it."""
    for tool_id in (EMBED, RERANK):
        entry = sample_config.tools[tool_id]
        sample_config.tools[tool_id] = entry.model_copy(update={"status": status})
    assert tools.build_toolsets(
        sample_config.agents["demo.researcher"], sample_config, fake_engine.checkpoint
    ) == []
    assert fake_engine.checkpointed == []


def test_enabled_entries_load_as_named_checkpointed_tools(
    enabled: RuntimeConfig, nim: FakeNim, fake_engine: FakeEngine
) -> None:
    loaded = toolsets(enabled, fake_engine)
    assert list(loaded) == [EMBED, RERANK]
    assert list(loaded[EMBED].tools) == ["nvidia_semantic_search"]
    assert list(loaded[RERANK].tools) == ["nvidia_rerank"]
    # Network I/O: checkpointed although the effects are read.
    assert fake_engine.checkpointed == ["nvidia_semantic_search", "nvidia_rerank"]
    # One durable step name per entry, made from its kind and id.
    names = {ts.id: next(iter(ts.tools.values())).function.__qualname__ for ts in loaded.values()}
    assert names == {EMBED: f"nvidia-embedding[{EMBED}]", RERANK: f"nvidia-rerank[{RERANK}]"}


def test_enabled_entries_build_without_their_env_vars(
    enabled: RuntimeConfig, fake_engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enabling the shipped entries does not tie every agent's build (and so worker start)
    to the NVIDIA variables: only calls of the tools fail, naming what is unset."""
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    built = agents.build_all(enabled, fake_engine)
    assert set(built) == set(enabled.agents)
    assert "nvidia_rerank" in fake_engine.checkpointed


@pytest.mark.parametrize("tool_id", [EMBED, RERANK])
@pytest.mark.parametrize("unset", ["url", "model", "key"])
async def test_unset_env_var_is_a_tool_failure_naming_it(
    enabled: RuntimeConfig, nim: FakeNim, monkeypatch: pytest.MonkeyPatch, tool_id: str, unset: str
) -> None:
    entry = enabled.tools[tool_id]
    name = {
        "url": entry.endpoint_env,
        "model": entry.model_env,
        "key": "NVIDIA_API_KEY",
    }[unset]
    assert name
    monkeypatch.delenv(name)
    fn = tool_function(enabled, tool_id)  # builds without it
    with pytest.raises(ToolFailed) as err:
        await fn(query=QUESTION, passages=PASSAGES)
    assert err.value.message.startswith(nvidia_retrieval.tool_name(tool_id) + ": ")
    assert f"environment variable {name!r}" in err.value.message
    assert API_KEY not in err.value.message
    assert nim.requests == []


@pytest.mark.parametrize("field", ["endpoint_env", "model_env"])
def test_entry_without_endpoint_or_model_env_is_a_config_error(
    enabled: RuntimeConfig, field: str
) -> None:
    enabled.tools[RERANK] = enabled.tools[RERANK].model_copy(update={field: None})
    with pytest.raises(ConfigError, match=f"needs {field}"):
        toolsets(enabled, FakeEngine())


@pytest.mark.parametrize(
    "ref", ["NVIDIA_API_KEY", "vault://nvidia", "env://", "nvapi-FAKE-PASTED-SECRET"]
)
def test_unsupported_credential_ref_is_a_config_error(enabled: RuntimeConfig, ref: str) -> None:
    enabled.tools[RERANK] = enabled.tools[RERANK].model_copy(update={"credential_ref": ref})
    with pytest.raises(ConfigError, match="unsupported credential_ref") as err:
        toolsets(enabled, FakeEngine())
    assert "PASTED-SECRET" not in str(err.value)  # a key pasted there is not echoed


@pytest.mark.parametrize("url", ["private-host/x", "ftp://private-host/x", "http:///private"])
async def test_endpoint_must_be_an_http_url(
    enabled: RuntimeConfig, nim: FakeNim, monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("NVIDIA_RERANK_URL", url)
    with pytest.raises(ToolFailed, match="NVIDIA_RERANK_URL must be an http") as err:
        await call(enabled, RERANK)
    assert "private" not in err.value.message  # the value is not echoed: it may be private
    assert nim.requests == []


def test_endpoint_repr_hides_the_key(enabled: RuntimeConfig, nim: FakeNim) -> None:
    ep = nvidia_retrieval.endpoint(enabled.tools[RERANK])
    assert ep.api_key == API_KEY
    assert API_KEY not in repr(ep)


def test_tool_name_is_made_from_the_entry_id() -> None:
    assert nvidia_retrieval.tool_name("nvidia.rerank") == "nvidia_rerank"
    assert nvidia_retrieval.tool_name("lab.embed-v2/x") == "lab_embed-v2_x"
    with pytest.raises(ConfigError, match="longer than 64"):
        nvidia_retrieval.tool_name("x" * 65)


def test_two_entries_of_one_kind_serve_one_agent(
    enabled: RuntimeConfig, nim: FakeNim, fake_engine: FakeEngine
) -> None:
    """Adding another retrieval model is a config entry: it gets its own tool name."""
    enabled.tools["lab.rerank"] = enabled.tools[RERANK].model_copy(update={"id": "lab.rerank"})
    enabled.agents["demo.researcher"].tools.append("lab.rerank")
    names = [name for ts in toolsets(enabled, fake_engine).values() for name in ts.tools]
    assert names == ["nvidia_semantic_search", "nvidia_rerank", "lab_rerank"]


# -- request and response ------------------------------------------------------------------


async def test_semantic_search_request_and_result(enabled: RuntimeConfig, nim: FakeNim) -> None:
    result = await call(enabled, EMBED, top_k=2)

    query, passages = nim.requests
    for request in (query, passages):
        assert request.path == EMBED_PATH
        assert request.headers["authorization"] == f"Bearer {API_KEY}"
        assert request.headers["content-type"] == "application/json"
        assert request.headers["accept"] == "application/json"
    common = {"model": EMBED_MODEL, "encoding_format": "float", "truncate": "END"}
    assert query.body == {"input": [QUESTION], "input_type": "query", **common}
    assert passages.body == {"input": PASSAGES, "input_type": "passage", **common}

    # The fake returns 'data' in reverse order: results are placed by 'index'.
    expected = sorted(
        ((cosine(vector(QUESTION), vector(p)), i) for i, p in enumerate(PASSAGES)), reverse=True
    )[:2]
    assert result == [
        {"index": i, "similarity": round(score, 4), "text": PASSAGES[i]} for score, i in expected
    ]
    assert result[0]["index"] == ANSWER


async def test_rerank_request_and_result(enabled: RuntimeConfig, nim: FakeNim) -> None:
    nim.replies.append(Reply(body={
        "rankings": [  # not sorted: the tool orders by logit itself
            {"index": 0, "logit": -1.5},
            {"index": 2, "logit": 4.55078125},
            {"index": 1, "logit": 0.25},
        ],
        "usage": {"prompt_tokens": 233, "total_tokens": 233},
    }))
    result = await call(enabled, RERANK, top_n=2)

    (request,) = nim.requests
    assert request.path == RERANK_PATH
    assert request.headers["authorization"] == f"Bearer {API_KEY}"
    assert request.headers["content-type"] == "application/json"
    assert request.body == {
        "model": RERANK_MODEL,
        "query": {"text": QUESTION},
        "passages": [{"text": p} for p in PASSAGES],
        "truncate": "END",
    }
    assert result == [
        {"index": 2, "logit": 4.5508, "text": PASSAGES[2]},
        {"index": 1, "logit": 0.25, "text": PASSAGES[1]},
    ]


async def test_without_credential_ref_no_authorization_header(
    enabled: RuntimeConfig, nim: FakeNim
) -> None:
    enabled.tools[RERANK] = enabled.tools[RERANK].model_copy(update={"credential_ref": None})
    await call(enabled, RERANK)
    assert "authorization" not in nim.requests[0].headers


# -- errors --------------------------------------------------------------------------------

HTTP_ERRORS = [
    # Problem details, as the hosted API gives for a rejected key.
    (401, {"type": "about:blank", "title": "Unauthorized", "status": 401,
           "detail": "Authentication failed"}, "HTTP 401 Unauthorized: Authentication failed"),
    # PaymentRequiredError, documented for reranking.
    (402, {"detail": "Account credits exhausted", "type": "payment_required"},
     "HTTP 402 Payment Required: Account credits exhausted"),
    # HTTPValidationError, documented for reranking.
    (422, {"detail": [{"loc": ["body", "passages"], "msg": "Field required", "type": "missing"}]},
     "HTTP 422 Unprocessable Entity: body.passages: Field required"),
    # The 400 body documented for embeddings.
    (400, {"object": "error", "message": "Input length exceeds the maximum", "detail": {},
           "type": "invalid_request_error"},
     "HTTP 400 Bad Request: Input length exceeds the maximum"),
    (429, {"error": {"message": "Rate limit exceeded"}}, "HTTP 429 Too Many Requests: Rate limit"),
    (503, "<html><body>Service Unavailable</body></html>",
     "HTTP 503 Service Unavailable: <html><body>Service Unavailable</body></html>"),
    # An asynchronous answer (NVIDIA Cloud Functions polling) is not followed.
    (202, {"status": "pending"}, 'HTTP 202 Accepted: {"status": "pending"}'),
]


@pytest.mark.parametrize("tool_id", [EMBED, RERANK])
@pytest.mark.parametrize("status,body,message", HTTP_ERRORS, ids=[str(e[0]) for e in HTTP_ERRORS])
async def test_http_error_is_a_tool_failure_with_the_servers_reason(
    enabled: RuntimeConfig, nim: FakeNim, tool_id: str, status: int, body: Any, message: str
) -> None:
    nim.replies.append(Reply(status, body))
    with pytest.raises(ToolFailed) as err:
        await call(enabled, tool_id)
    assert message in err.value.message
    assert err.value.message.startswith(nvidia_retrieval.tool_name(tool_id) + ": ")
    assert API_KEY not in err.value.message
    assert nim.base_url.removeprefix("http://") not in err.value.message


def _v(index: Any, embedding: Any = None) -> dict[str, Any]:
    return {"index": index, "embedding": [1.0, 0.0] if embedding is None else embedding}


# Bodies for the passage request of two passages; the query embedding before it is [1, 0].
EMBEDDING_MALFORMED = [
    ("not JSON", "ok"),
    ("not an object", []),
    ("no data", {"object": "list"}),
    ("one embedding too few", {"data": [_v(0)]}),
    ("index out of range", {"data": [_v(0), _v(5)]}),
    ("repeated index", {"data": [_v(0), _v(0)]}),
    ("index not an int", {"data": [_v(0), _v("1")]}),
    ("not numbers", {"data": [_v(0), _v(1, ["a", "b"])]}),
    ("base64 string", {"data": [_v(0), _v(1, "AACAPwAAAAA=")]}),
    ("empty vector", {"data": [_v(0), _v(1, [])]}),
    ("zero vector", {"data": [_v(0), _v(1, [0.0, 0.0])]}),
    ("lengths differ", {"data": [_v(0), _v(1, [1.0, 0.0, 0.0])]}),
    ("longer than the query's", {"data": [_v(0, [1.0, 0.0, 0.0]), _v(1, [1.0, 0.0, 0.0])]}),
]


@pytest.mark.parametrize(
    "problem,body", EMBEDDING_MALFORMED, ids=[e[0] for e in EMBEDDING_MALFORMED]
)
async def test_malformed_embedding_response_is_a_tool_failure(
    enabled: RuntimeConfig, nim: FakeNim, problem: str, body: Any
) -> None:
    nim.replies.extend([Reply(body={"data": [_v(0)]}), Reply(body=body)])
    with pytest.raises(ToolFailed, match=NOT_THE_DOCUMENTED_SHAPE):
        await call(enabled, EMBED, passages=["first passage", "second passage"])


RERANK_MALFORMED = [
    ("not JSON", "ok"),
    ("no rankings", {"usage": {}}),
    ("empty rankings", {"rankings": []}),
    ("index out of range", {"rankings": [{"index": 3, "logit": 1.0}]}),
    ("repeated index", {"rankings": [{"index": 0, "logit": 1.0}, {"index": 0, "logit": 2.0}]}),
    ("bool index", {"rankings": [{"index": True, "logit": 1.0}]}),
    ("logit not a number", {"rankings": [{"index": 0, "logit": "high"}]}),
    ("logit NaN", '{"rankings": [{"index": 0, "logit": NaN}]}'),
]


@pytest.mark.parametrize("problem,body", RERANK_MALFORMED, ids=[e[0] for e in RERANK_MALFORMED])
async def test_malformed_rerank_response_is_a_tool_failure(
    enabled: RuntimeConfig, nim: FakeNim, problem: str, body: Any
) -> None:
    nim.replies.append(Reply(body=body))
    with pytest.raises(ToolFailed, match=NOT_THE_DOCUMENTED_SHAPE):
        await call(enabled, RERANK)


@pytest.mark.parametrize("tool_id", [EMBED, RERANK])
async def test_no_answer_within_timeout_seconds_is_a_tool_failure(
    enabled: RuntimeConfig, nim: FakeNim, tool_id: str
) -> None:
    enabled.tools[tool_id] = enabled.tools[tool_id].model_copy(update={"timeout_seconds": 1})
    nim.replies.append(Reply(delay=10))
    started = time.monotonic()
    with pytest.raises(ToolFailed, match="did not answer within 1 seconds"):
        await call(enabled, tool_id)
    assert time.monotonic() - started < 5


async def test_the_time_limit_covers_both_embedding_requests(
    enabled: RuntimeConfig, nim: FakeNim
) -> None:
    """Each request alone is within the limit; together they are not."""
    enabled.tools[EMBED] = enabled.tools[EMBED].model_copy(update={"timeout_seconds": 1})
    nim.replies.extend([
        Reply(body={"data": [{"index": 0, "embedding": [1.0]}]}, delay=0.7),
        Reply(body={"data": [{"index": 0, "embedding": [1.0]}]}, delay=0.7),
    ])
    with pytest.raises(ToolFailed, match="did not answer within 1 seconds"):
        await call(enabled, EMBED, passages=["one passage"])


async def test_unreachable_endpoint_is_a_tool_failure(
    enabled: RuntimeConfig, nim: FakeNim, monkeypatch: pytest.MonkeyPatch
) -> None:
    with socket.socket() as s:  # a port nothing listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setenv("NVIDIA_RERANK_URL", f"http://127.0.0.1:{port}/v1/ranking")
    with pytest.raises(ToolFailed, match=r"could not reach the endpoint \(ConnectError\)") as err:
        await call(enabled, RERANK)
    assert str(port) not in err.value.message


# -- through an agent ----------------------------------------------------------------------


def _returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]


def researcher(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Searches, reranks the two best, then answers with the top passage's index."""
    returns = _returns(messages)
    if not returns:
        args = {"query": QUESTION, "passages": PASSAGES, "top_k": 2}
        return ModelResponse(parts=[ToolCallPart("nvidia_semantic_search", args, "search-1")])
    if len(returns) == 1:
        shortlist = [hit["text"] for hit in returns[0].content]
        args = {"query": QUESTION, "passages": shortlist}
        return ModelResponse(parts=[ToolCallPart("nvidia_rerank", args, "rerank-1")])
    best = returns[1].content[0]["text"]
    return ModelResponse(parts=[TextPart(f"answer: passage {PASSAGES.index(best)}")])


async def test_agent_calls_both_tools_through_the_registry(
    enabled: RuntimeConfig, nim: FakeNim, fake_engine: FakeEngine
) -> None:
    agent = Agent(FunctionModel(researcher), name="t.researcher",
                  toolsets=list(toolsets(enabled, fake_engine).values()))
    result = await agent.run("Which planet is red?")

    assert result.output == f"answer: passage {ANSWER}"
    search, rerank = _returns(result.all_messages())
    assert (search.tool_name, rerank.tool_name) == ("nvidia_semantic_search", "nvidia_rerank")
    assert [hit["index"] for hit in rerank.content] == [0, 1]  # indexes into the shortlist
    assert [r.path for r in nim.requests] == [EMBED_PATH, EMBED_PATH, RERANK_PATH]


async def test_test_model_agent_calls_both_tools(
    enabled: RuntimeConfig, nim: FakeNim, fake_engine: FakeEngine
) -> None:
    model = TestModel()
    loaded = list(toolsets(enabled, fake_engine).values())
    agent = Agent(model, name="t.researcher", toolsets=loaded)
    result = await agent.run("go")
    names = {t.name for t in model.last_model_request_parameters.function_tools}
    assert names == {"nvidia_semantic_search", "nvidia_rerank"}
    returns = _returns(result.all_messages())
    assert {r.tool_name for r in returns} == names
    assert [r.outcome for r in returns] == ["success", "success"], [r.content for r in returns]
    score = {"nvidia_semantic_search": "similarity", "nvidia_rerank": "logit"}
    for r in returns:
        assert r.content and all(set(hit) == {"index", score[r.tool_name], "text"}
                                 for hit in r.content)


def reporter(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Calls the rerank tool once, then reports what came back."""
    returns = _returns(messages)
    if not returns:
        args = {"query": QUESTION, "passages": PASSAGES}
        return ModelResponse(parts=[ToolCallPart("nvidia_rerank", args, "rerank-1")])
    return ModelResponse(parts=[TextPart(f"{returns[0].outcome}: {returns[0].content}")])


async def test_failure_reaches_the_model_and_the_run_goes_on(
    enabled: RuntimeConfig, nim: FakeNim, fake_engine: FakeEngine
) -> None:
    nim.replies.append(Reply(503, {"detail": "Function is not ready"}))
    agent = Agent(FunctionModel(reporter), name="t.reporter",
                  toolsets=list(toolsets(enabled, fake_engine).values()))
    result = await agent.run("go")
    assert result.output == (
        "failed: nvidia_rerank: the endpoint answered HTTP 503 Service Unavailable: "
        "Function is not ready"
    )


async def test_approval_always_defers_the_call(
    enabled: RuntimeConfig, nim: FakeNim, fake_engine: FakeEngine
) -> None:
    enabled.tools[RERANK] = enabled.tools[RERANK].model_copy(update={"approval": "always"})
    agent = Agent(FunctionModel(reporter), name="t.reporter",
                  toolsets=list(toolsets(enabled, fake_engine).values()))
    result = await agent.run("go", output_type=[str, DeferredToolRequests])
    assert isinstance(result.output, DeferredToolRequests)
    assert [c.tool_name for c in result.output.approvals] == ["nvidia_rerank"]
    assert nim.requests == []  # it did not run



# -- the live-check script, run against the fake ---------------------------------------------


def _load_smoke_script() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "scripts" / "smoke_nvidia_retrieval.py"
    spec = importlib.util.spec_from_file_location("smoke_nvidia_retrieval", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke = _load_smoke_script()


async def test_live_check_script_passes_on_a_well_behaved_endpoint(
    sample_config: RuntimeConfig, nim: FakeNim
) -> None:
    """The script checks entries that are not enabled yet: that is when it is needed."""
    for tool_id in (EMBED, RERANK):
        entry = sample_config.tools[tool_id]
        sample_config.tools[tool_id] = entry.model_copy(update={"status": "tested"})
    before = sample_config.model_dump()
    for tool_id in (EMBED, RERANK):
        verdict, detail = await smoke.check(sample_config.tools[tool_id], sample_config)
        assert verdict == "PASS", detail
    # One tool call each: two embedding requests (question, passages), one rerank request.
    assert [r.path for r in nim.requests] == [EMBED_PATH, EMBED_PATH, RERANK_PATH]
    assert sample_config.model_dump() == before  # the script changed nothing


async def test_live_check_script_reports_fail_and_skip(
    sample_config: RuntimeConfig, nim: FakeNim, monkeypatch: pytest.MonkeyPatch
) -> None:
    nim.replies.append(Reply(401, {"title": "Unauthorized", "detail": "Authentication failed"}))
    verdict, detail = await smoke.check(sample_config.tools[RERANK], sample_config)
    assert (verdict, detail) == (
        "FAIL", "nvidia_rerank: the endpoint answered HTTP 401 Unauthorized: Authentication failed"
    )

    # The wrong passage first.
    nim.replies.append(Reply(body={"rankings": [{"index": 0, "logit": 2.0}]}))
    verdict, detail = await smoke.check(sample_config.tools[RERANK], sample_config)
    assert verdict == "FAIL" and "passage 1 should come first" in detail

    monkeypatch.setenv("NVIDIA_RERANK_MODEL", "")  # set but empty: unset
    monkeypatch.delenv("NVIDIA_RERANK_URL")
    verdict, detail = await smoke.check(sample_config.tools[RERANK], sample_config)
    assert (verdict, detail) == ("SKIP", "not set: NVIDIA_RERANK_URL, NVIDIA_RERANK_MODEL")
    assert len(nim.requests) == 2  # no request for the skipped check


@pytest.mark.parametrize(
    "problem",
    ["url not http", "no model_env", "unsupported credential_ref"],
)
async def test_live_check_script_fails_on_a_misconfigured_entry(
    sample_config: RuntimeConfig, nim: FakeNim, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    """Only an unset variable is SKIP: any other configuration problem is FAIL (exit code 1)."""
    entry = sample_config.tools[RERANK]
    if problem == "url not http":
        monkeypatch.setenv("NVIDIA_RERANK_URL", "not-a-url/reranking")
        expected = "NVIDIA_RERANK_URL must be an http(s) URL"
    elif problem == "no model_env":
        entry = entry.model_copy(update={"model_env": None})
        expected = "needs model_env"
    else:
        entry = entry.model_copy(update={"credential_ref": "NVIDIA_API_KEY"})
        expected = "unsupported credential_ref"
    verdict, detail = await smoke.check(entry, sample_config)
    assert verdict == "FAIL" and expected in detail, detail
    assert nim.requests == []
