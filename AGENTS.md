# Rules for coding agents working in this repository

Read this file and [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) before writing any code.

## How to work

1. **One work package per branch and pull request.** Name the branch `wp<N>-short-name`. Do not start a WP whose dependencies are not merged.
2. **Build only what the WP says.** No extra features, abstractions or files. If something seems missing, write it in the PR description instead of building it.
3. **Do not change `contracts/`** unless the WP is WP1 or the PR includes an ADR in `docs/adr/` explaining the change.
4. **Respect the import table** in BUILD_PLAN section 4. `dbos` is imported only in `engine/`; provider classes only in `models/`; MCP classes only in `tools/`.
5. **Check upstream docs before using an external API.** Use the links in BUILD_PLAN section 3. Do not write Pydantic AI or DBOS calls from memory; these libraries changed in 2026. If the docs disagree with the build plan, stop and report it.
6. **Tests must pass offline.** Use `TestModel` or `FunctionModel`. No network and no API keys in automated tests.
7. **A WP is done only when its "Done when" test passes** with `uv run ruff check` and `uv run pytest` clean. Paste the test output in the PR.

## Known pitfalls

- `DBOSAgent` is deprecated. Use `capabilities=[DBOSDurability()]`.
- Construct every agent **before** `DBOS.launch()`.
- Every agent needs a unique, stable `name`; every `MCPToolset` needs a unique, stable `id`.
- Plain function tools are not checkpointed. Wrap tools that have side effects with the engine's `checkpoint()` and make them idempotent.
- Workflow code must be deterministic: no clock, random or I/O calls outside steps.
- Do not pass `CancellationToken` or `capabilities=` to `agent.run()` inside a workflow.
- Cancellation takes effect at the next step boundary, not immediately.

## Never

- Commit secrets, API keys, private URLs, hostnames, IP addresses, account IDs or internal file paths. This repository is public. Use `env://NAME` references and `.env.example` with names only.
- Hard-code a model ID, endpoint or provider in core code.
- Disable, skip or weaken a test to make it pass.
- Add a dependency not named in the WP without saying so in the PR description.
- Deploy, enable a service, or call a paid endpoint.
