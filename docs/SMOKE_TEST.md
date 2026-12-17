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
| — | nvidia-catalog | — | not yet run |
| — | deepseek | — | not yet run |
