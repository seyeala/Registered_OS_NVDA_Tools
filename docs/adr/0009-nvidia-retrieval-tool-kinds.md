# ADR-0009: NVIDIA embedding and rerank endpoints as tool kinds

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN WP16: "Register embedding and rerank endpoints as tools. Done when: each has a registry entry, an offline contract test and a recorded live check." The architecture plan (section 7, tier 1) lists Nemotron Embed and Rerank as "semantic search and retrieval ranking endpoints". BUILD_PLAN section 7 says a new tool kind is one loader in `tools/`, and adding a model must be a config entry, not code.

`ToolEntry` (WP1) has `kind: Literal["python", "mcp"]` and no field for a model id.

**What NVIDIA documents** (API reference, checked 2026-12-17; the `-infer` pages of [nvidia-nemotron-3_5-embed-1b](https://docs.api.nvidia.com/nim/reference/nvidia-nemotron-3_5-embed-1b-infer), [nvidia-llama-nemotron-embed-1b-v2](https://docs.api.nvidia.com/nim/reference/nvidia-llama-nemotron-embed-1b-v2-infer), [nvidia-nemotron-3_5-rerank-8b](https://docs.api.nvidia.com/nim/reference/nvidia-nemotron-3_5-rerank-8b-infer) and [nvidia-llama-nemotron-rerank-1b-v2](https://docs.api.nvidia.com/nim/reference/nvidia-llama-nemotron-rerank-1b-v2-infer), listed under [Retrieval APIs](https://docs.api.nvidia.com/nim/reference/retrieval-apis)):

- **Embeddings.** `POST https://integrate.api.nvidia.com/v1/embeddings` with a bearer token. Body: `input` (a string or a list of strings), `model` (required), `input_type` (`passage` or `query`; the models "require" it, and the wrong one causes "large drops in retrieval accuracy"), `encoding_format` (`float` or `base64`, default `float`) and `truncate`. The embed-1b-v2 page allows `NONE`, `START` and `END` (default `NONE`); the 3.5 page allows `NONE` and `END` (default `END`). Some models take more fields (`dimensions`, `modality`, `embedding_type`). Response: `{"object", "data": [{"object", "embedding", "index"}], "model", "usage"}`. Errors: 400 is documented as `{"object", "message", "detail", "type"}`; 401, 404, 413, 422, 500 and 503 are listed without a body.
- **Reranking.** `POST https://ai.api.nvidia.com/v1/retrieval/<model id>/reranking`: the model is part of the path and also goes in the body. Body: `model`, `query: {"text"}`, `passages: [{"text"}]` (1 to 512 or 1 to 1000 items) and `truncate` (`NONE` or `END`; the default is `NONE` for rerank-8b and `END` for rerank-1b-v2). Response: `{"rankings": [{"index", "logit"}], "usage"}`, sorted by descending logit. Errors: 402 `{"detail", "type"}`, 422 `{"detail": [{"loc", "msg", "type"}]}`.

**What upstream Pydantic AI provides** (installed 2.82.0 source and the embeddings, timeouts and DBOS durability guides):

- `OpenAIEmbeddingModel` works with any OpenAI-compatible embeddings endpoint, and NVIDIA's `input_type` and `truncate` could go in `EmbeddingSettings(extra_body=...)`. But it has three problems here:
  1. It needs a `Provider` (`OpenAIProvider`). Design rule 2 and the import table allow provider classes only in `models/`, and `tools/` may not import `models/`.
  2. It does not pass `encoding_format`, so the `openai` SDK (3.72.0, `openai/lib/_parsing/_embeddings.py`) asks for `base64` and decodes the string as float32. NVIDIA documents the `base64` option but not its byte layout. Asking for floats would mean overriding the SDK's own field through `extra_body`.
  3. The SDK retries twice by default (`DEFAULT_MAX_RETRIES = 2`). Turning that off needs a custom `AsyncOpenAI` client as well.
- There is no reranker. The embeddings guide says: "Pydantic AI does not ship a reranker provider class, so you bring your own."
- `ToolFailed` reports a terminal tool failure: the model sees the message as the tool's result, and the tool's retry budget is not used.
- `FunctionToolset(timeout=...)` turns an expired call into `ModelRetry("Timed out after N seconds.")`, which uses up the tool's retry budget; once it is spent, the run fails. The timeouts guide recommends enforcing the deadline inside the tool body and raising `ToolFailed` or `ModelRetry`.
- DBOS does not wrap function tools. The DBOS durability guide says to "decorate with `@DBOS.step` if the function involves non-determinism or I/O".

## Decision

1. **Contract change** in `contracts/registry.py`, both additive:
   - `ToolEntry.kind` gains `"nvidia-embedding"` and `"nvidia-rerank"`.
   - `ToolEntry.model_env: str | None = None`: the env var that holds the model id an endpoint tool sends, like `ModelEntry.id_env`. There is no field for a literal model id, so configuration never names a model.

   Existing configuration and stored data stay valid. Alternatives that were rejected:
   - **Python-kind tools whose target reads its own entry.** The python loader passes no entry to its target, and there is still no field for the model id. This would need the same new field, plus a new convention for the python loader.
   - **`kind: str`, checked against the registered loaders when tools are built.** This matches BUILD_PLAN section 7 ("1 file") better. But `config` cannot import `tools`, so a mistyped kind would only be found when an agent that uses the entry is built, not when the configuration loads.
   - **The entry names a provider profile** (`nvidia-catalog/embeddings`). The rerank URL is a different host from the provider's base URL and contains the model. A loader receives only its entry, and `tools/` may not import `models/`.
   - **One kind `nvidia-retrieval` that puts the operation in `transport`.** `transport` says how a tool is reached. Two kinds keep one request shape per loader.

2. **Code.** `tools/nvidia_retrieval.py` handles requests and responses. `tools/__init__.py` registers the two loaders, which wrap the result the same way as other kinds (checkpoint, approval). An entry gives:
   - `endpoint_env`: the full URL the request is posted to. Because of this, the code builds no paths and works with any endpoint that has the same request shape.
   - `model_env`.
   - `credential_ref`: sent as `Authorization: Bearer`. It is optional; without it, no header is sent.
   - `timeout_seconds`.
   - `approval`.

   **When configuration is checked.** What needs no environment is checked when the toolset is built and is a `ConfigError`: a missing `endpoint_env` or `model_env`, a `credential_ref` that is not `env://NAME`, and an id too long for a tool name. The variables themselves (URL, model id, key) are read each time the tool is called. An unset variable or a URL that is not http(s) is then a tool failure (item 6) that names the variable, never its value.

   This differs from the `mcp` kind, which resolves its variables when it is built. The engine builds every configured agent before it launches (`agents.build_all`), and `demo.researcher` lists both entries. If the variables were read at build time, enabling the entries would stop the worker, and every agent in it, from starting on any machine without all five NVIDIA variables, the offline test suite included. Read at call time, a machine without them still starts, and only calls of these tools fail, with a message the model can pass on.

3. **What the model gets.**
   - **`nvidia-embedding` gives a `semantic_search(query, passages, top_k=5)` tool.** A raw vector is thousands of floats per text (2048 for nemotron-3.5-embed-1b). A language model cannot use that, it would fill the model's context, and there is no vector store to keep it in. The tool embeds the query with `input_type: query` and the passages with `input_type: passage`, the asymmetric use NVIDIA documents. That takes two requests, because `input_type` applies to a whole request. It then ranks the passages by cosine similarity and returns the best `top_k` as `{index, similarity, text}`.
   - **`nvidia-rerank` gives a `rerank(query, passages, top_n=5)` tool.** It returns the best `top_n` passages as `{index, logit, text}`. The tool sorts them by logit itself rather than relying on the order of the response.
   - **Names.** The tool name is the entry id, with every character other than `[A-Za-z0-9_-]` replaced by `_` (`nvidia.rerank` becomes `nvidia_rerank`), up to 64 characters. One agent can therefore use two entries of the same kind, and another model is just another entry.
   - Scores are rounded to four decimal places to keep results short.

4. **Fixed request fields.** Embeddings always send `encoding_format: "float"`. Both kinds send `truncate: "END"`, which all four models checked accept: a text longer than the model's context is cut at the end instead of failing the call, whatever the model's default (it differs between models). The cost is that the end of a very long passage is not considered. No model-specific field (`dimensions`, `modality`, `embedding_type`) is sent. A model that needs one would need a further field.

5. **HTTP.** A small client on `httpx2`, Pydantic AI's own HTTP library, now declared as a direct dependency (listed in ADR-0002). Both kinds share it. The reasons are in the Context: provider classes must stay out of `tools/`, `OpenAIEmbeddingModel` does not ask for floats and retries by default, and the reranker needs a client anyway.

6. **Errors reach the model as `ToolFailed`**, the run goes on, and messages never contain the URL or the key:
   - **An unset variable or a URL that is not http(s)** names the variable (item 2). No request is sent.
   - **An HTTP error** gives the status, the reason phrase and NVIDIA's detail. The detail is read from each documented shape (422 list, 402 `detail`, 400 `message`), from problem-details `title`/`detail`, and from OpenAI-style `error.message`; anything else is passed on as text. It is cut to 500 characters.
   - **Any status other than 200** is an error, including 202 (an asynchronous result, which the tool does not poll).
   - **No answer within `timeout_seconds`.** One deadline (`asyncio.timeout`) covers every request of the call, and the HTTP client has the same timeout. The upstream tool timeout is not used, because an expired call would use up the retry budget and then end the run.
   - **An unreachable endpoint** is reported by the exception class name only.
   - **A response without the documented shape**: not JSON, the wrong count, bad or repeated indexes, numbers that are not finite, base64 strings, empty or zero vectors, or vectors of different lengths.

7. **Durability.** The loader always checkpoints the call (`engine.checkpoint`), whatever its `effects`, because network I/O must run in a step. Each entry gets its own step name, `tool:agent_runtime.tools.nvidia_retrieval.<kind>[<entry id>]`. Like an `MCPToolset` id, an entry id must therefore not change while tasks that use it are in flight. A `ToolFailed` is recorded as the step's error and replayed on recovery.

8. **Registry entries.** `config/tools.yaml` has `nvidia.semantic_search` and `nvidia.rerank`:
   - env var names only (`NVIDIA_EMBED_URL`, `NVIDIA_EMBED_MODEL`, `NVIDIA_RERANK_URL`, `NVIDIA_RERANK_MODEL`, in `.env.example`);
   - `credential_ref: env://NVIDIA_API_KEY`;
   - `effects: read`, `idempotency: natural`, `approval: never`;
   - `status: tested`, meaning the offline contract tests pass. An entry becomes `enabled` only once the owner has run `scripts/smoke_nvidia_retrieval.py` and recorded the result in `docs/SMOKE_TEST.md`.

   The new agent `demo.researcher` lists both tools. It runs on `test/chat`, and its tools are not loaded until they are enabled.

## Consequences

- Adding another NVIDIA retrieval model is a `tools.yaml` entry and its env vars. Any other endpoint with the same request and response shape can be added the same way.
- Each new tool kind still needs a line in the `kind` literal and an ADR, so section 7's "1 file + test" is an understatement for tool kinds.
- Endpoint token usage (the response's `usage`) is not counted in task usage or budgets. A call counts as one tool call.
- Only text is supported. The image inputs of the 3.5 models are not exposed.
- The entry's `retry` and `max_concurrency` are not applied, as for the existing kinds. A failed call is not retried; the model may call again.
- The embedding tool embeds the passages again on every call. Nothing is cached.
- NVIDIA's error detail is passed to the model (shortened), and it may repeat parts of the input.
- Each call opens its own HTTP client.

## Evidence

- `uv run ruff check` and `uv run pytest` pass offline. No request is sent to NVIDIA, or to any network host: all endpoints are an in-process fake on 127.0.0.1 (`tests/fake_nim.py`).
- `tests/unit/test_nvidia_retrieval.py`:
  - **Request shape:** URL path; `Authorization: Bearer` from `credential_ref` (and none without one); `Content-Type` and `Accept`; the exact JSON body.
  - **Response parsing:** embeddings placed by `index`; rankings sorted.
  - **Errors:** seven HTTP error shapes for each kind; 13 malformed embedding bodies and 8 malformed rerank bodies; the deadline, alone and across both embedding requests; an unreachable endpoint.
  - **Configuration:** build-time config errors; with the entries enabled and no NVIDIA variable set, every configured agent still builds (`agents.build_all`) and a call fails naming the unset variable; entries with any status other than `enabled` are not loaded; tool names; two entries of one kind; `approval: always`.
  - **Agents:** a `FunctionModel` agent and a `TestModel` agent call both tools through the registry. A failure reaches the model and the run goes on.
  - **Live-check script:** run against the fake, it reports PASS, FAIL and SKIP. SKIP only when a variable the entry names is unset; a misconfigured entry or URL is FAIL.
- `tests/integration/test_nvidia_retrieval_dbos.py` (DBOS engine, worker in-process): every call is a recorded step named after its entry, and a `ToolFailed` is recorded and reaches the model. A task forked from the step after the tool calls sends no request again. As a control, one forked from the rerank step sends the rerank request again.
- **Not verified:** any real endpoint. The recorded live check is the owner's step (`docs/SMOKE_TEST.md`).
