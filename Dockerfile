# Worker image: agent-rt on Python 3.12, dependencies from uv.lock. See docs/POSTGRES.md.
# No secrets are baked in: database URL and provider keys come from the environment.

FROM python:3.12-slim AS build
# uv from PyPI, pinned so builds are reproducible.
ARG UV_VERSION=0.11.32
RUN pip install --no-cache-dir "uv==${UV_VERSION}"
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_CACHE=1
WORKDIR /app
# Dependencies first, so code changes do not reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 agent
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
# Default configuration; compose.yaml mounts ./config over it read-only.
COPY config ./config
ENV PATH="/app/.venv/bin:${PATH}" \
    AGENT_RT_CONFIG=/app/config \
    PYDANTIC_AI_NO_VERSION_CHECK=1 \
    PYTHONUNBUFFERED=1
USER agent
# Writable working directory, e.g. for the default SQLite file when no URL is set.
WORKDIR /home/agent
# Owned by the user, so the volume compose.yaml mounts here is too.
RUN mkdir -m 700 training_pairs
ENTRYPOINT ["agent-rt"]
CMD ["worker"]
