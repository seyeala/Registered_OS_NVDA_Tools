# ADR-0002: Pinned dependency versions for the day-one spike

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN WP0 asks for the latest stable versions to be pinned in `uv.lock` and listed here. Upstream APIs changed during 2026, so every later work package is written against these exact versions.

## Decision

`uv.lock` pins the following (Python 3.12):

| Package | Version | Why it is here |
|---|---|---|
| pydantic-ai (and pydantic-ai-slim) | 2.82.0 | Agent harness, models, MCP client, DBOS integration |
| pydantic-evals | 2.82.0 | Mode evaluation task sets (WP12); dev dependency, already pulled in by pydantic-ai |
| dbos | 3.8.0 | Durable engine (via the `dbos` extra) |
| temporalio | 1.38.0 | Second durable engine (WP15, ADR-0008), via the `temporal` extra; installed for every deployment, imported only when `ENGINE=temporal` |
| nexus-rpc / types-protobuf | 1.6.0 / 7.35.1.20261215 | Pulled in by temporalio |
| mcp | 2.3.0 | MCP protocol library (pulled in by pydantic-ai) |
| openai | 3.72.0 | OpenAI-compatible model client (pulled in by pydantic-ai) |
| httpx2 | 2.18.1 | HTTP client of the NVIDIA retrieval tools (WP16, ADR-0009); pydantic-ai's own HTTP library, declared because `tools/` imports it |
| markdownify (with beautifulsoup4 4.15.0, soupsieve 4.1.6) | 1.2.4 | HTML to Markdown for tool kind `web` (ADR-0013), via the `web-fetch` extra of pydantic-ai-slim |
| pydantic | 2.14.4 | Contracts |
| pyyaml | 6.0.5 | Config files |
| typer | 0.29.4 | CLI |
| pytest / pytest-asyncio / ruff | 9.2.0 / 1.5.0 / 0.17.7 | Dev only |

**Deviation from the build plan:** the plan names `pydantic-ai[dbos,mcp]`. In 2.82.0 the `pydantic-ai` package has no `mcp` extra; MCP support is already included in its default set (`pydantic-ai-slim[...,mcp,...]`). The dependency is therefore `pydantic-ai[dbos]`; WP15 extends it to `pydantic-ai[dbos,temporal]` (ADR-0008).

## Consequences

- Upgrades are their own pull request with the full test suite (BUILD_PLAN section 8).
- The full `pydantic-ai` package also brings other provider SDKs; switching to `pydantic-ai-slim[dbos,mcp,openai]` would shrink the install and can be decided later.

## Evidence

`uv sync --locked && uv run pytest` passes on a clean clone.
