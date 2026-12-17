# Live provider smoke test (WP9)

A manual check that each configured provider can do multi-turn tool calling with the demo agent. It calls real endpoints with the owner's keys, so it is **not** part of the automated tests.

## Run it

1. Copy `.env.example` to `.env` and set, for each provider you want to check:
   - NVIDIA Build: `NVIDIA_BASE_URL`, `NVIDIA_API_KEY`, `NVIDIA_CHAT_MODEL`
   - DeepSeek: `DEEPSEEK_API_KEY`, `DEEPSEEK_CHAT_MODEL`

   Look up current model IDs in each provider's catalog; do not hard-code them.
2. Load the variables and run:

   ```bash
   set -a; source .env; set +a
   uv run python scripts/smoke_live.py
   ```

   Add `--provider nvidia-catalog` to check one provider only. Providers whose variables are unset are reported as `SKIP`.

## What it checks

The demo agent gets one prompt that needs two tools: `add` (MCP, stdio) for 17 + 25 and `word_count` (Python) for a five-word phrase. A provider passes when the model calls both tools, both return the right values (42 and 5), and the final answer contains both numbers.

Exit code is 1 if any provider fails.

## Results

Record pass/fail per provider here, with the date and model ID. Keep raw logs, endpoints and keys private.

| Date | Provider | Model | Result |
|---|---|---|---|
| 2026-12-17 | nvidia-catalog | nvidia/nemotron-3.5-super-vl-120b-a12b | PASS (4 messages: both tools called, answer states 42 and 5) |
| 2026-12-17 | deepseek | — | not run (no key; skipped) |
| 2026-12-17 | nvidia-catalog | nvidia/nemotron-3-ultra-550b-a55b | PASS (6 messages) |
| 2026-12-17 | nvidia-catalog | moonshotai/kimi-k3.1-pro | not completed: the free endpoint answered 503 Overloaded on 4 tries |

## NVIDIA retrieval tools (WP16)

A manual check that the two NVIDIA retrieval tools in `config/tools.yaml` work against the real endpoints: `nvidia.semantic_search` (kind `nvidia-embedding`) and `nvidia.rerank` (kind `nvidia-rerank`), see ADR-0009. Like the provider check above, it uses the owner's key and is not part of the automated tests. The offline contract tests (`tests/unit/test_nvidia_retrieval.py`) run this script's check against a local fake endpoint.

Both entries have `status: tested` until this check is recorded. Then set `status: enabled` for each entry that passed, in a pull request that adds its row below. Enabling an entry does not make its variables necessary elsewhere: they are read when the tool is called, so a worker without them still starts, and a call of the tool fails with a message naming the unset variable.

### Run it

1. In `.env`, set `NVIDIA_API_KEY` and, for each tool:
   - `nvidia.semantic_search`: `NVIDIA_EMBED_URL` and `NVIDIA_EMBED_MODEL`
   - `nvidia.rerank`: `NVIDIA_RERANK_URL` and `NVIDIA_RERANK_MODEL`

   Pick an embedding and a reranking model from the [Retrieval APIs](https://docs.api.nvidia.com/nim/reference/retrieval-apis) list. Each URL is the full URL the request is posted to, as the model's API reference page shows it. At the time of writing (December 2026), NVIDIA's reference posts embeddings to `https://integrate.api.nvidia.com/v1/embeddings` and reranking to `https://ai.api.nvidia.com/v1/retrieval/<model id>/reranking`; check the page of the model you choose. The model id is the `model` value of the same page.
2. Load the variables and run:

   ```bash
   set -a; source .env; set +a
   uv run python scripts/smoke_nvidia_retrieval.py
   ```

   Add `--tool nvidia.rerank` to check one tool only. A tool is reported as `SKIP` when a variable its entry names is unset or empty; any other configuration problem, such as a URL that is not http(s), is a `FAIL`.

### What it checks

For each entry, whatever its status, the script builds the tool as the runtime does and has a scripted model call it once through an agent, with a fixed question and three passages, one of which answers it. A tool passes when the call succeeds, the result has the documented shape (`index`, `text`, and `similarity` or `logit`), and the answering passage comes first. One embedding call sends two requests (the question, then the passages); one rerank call sends one.

Exit code is 1 if any tool fails. A failure prints the message the model would see, for example the HTTP status and NVIDIA's error detail; it never contains the key or the URL.

### Results

Record pass/fail per tool here, with the date and model ID. Keep raw logs, endpoints and keys private.

| Date | Tool | Model | Result |
|---|---|---|---|
| 2026-12-17 | nvidia.semantic_search | nvidia/nemotron-3.5-embed-8b | PASS (answering passage ranked first, similarity 0.61) |
| 2026-12-17 | nvidia.rerank | nvidia/nemotron-3.5-rerank-8b | PASS (answering passage ranked first) |
