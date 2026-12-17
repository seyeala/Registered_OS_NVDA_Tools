"""WP14: Compose and Dockerfile keep the public-repository rules; test databases are unique.

These read the files only. Running the stack is covered by docs/POSTGRES.md and the
``postgres`` CI job.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from tests.conftest import fresh_database_url

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load((ROOT / "compose.yaml").read_text())


def test_profiles(compose: dict) -> None:
    services = compose["services"]
    in_profile = {
        p: {name for name, svc in services.items() if p in svc.get("profiles", [])}
        for p in ("db", "worker")
    }
    assert in_profile == {"db": {"postgres"}, "worker": {"postgres", "worker"}}
    assert services["worker"]["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert "healthcheck" in services["postgres"]


def test_published_ports_are_loopback_only(compose: dict) -> None:
    for name, svc in compose["services"].items():
        for port in svc.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name} publishes {port!r}"


def test_no_password_in_compose(compose: dict) -> None:
    pg_env = compose["services"]["postgres"]["environment"]
    assert pg_env["POSTGRES_PASSWORD"].startswith("${POSTGRES_PASSWORD:?")
    url = compose["services"]["worker"]["environment"]["DBOS_SYSTEM_DATABASE_URL"]
    assert "${POSTGRES_PASSWORD:?" in url
    assert "POSTGRES_HOST_AUTH_METHOD" not in pg_env


def test_dockerfile_rules() -> None:
    text = (ROOT / "Dockerfile").read_text()
    assert "uv sync --locked --no-dev" in text
    users = re.findall(r"^USER\s+(\S+)", text, flags=re.M)
    assert users and users[-1] not in ("root", "0"), "final stage must run as non-root"
    assert not re.search(r"^(ENV|ARG)\s.*(KEY|TOKEN|SECRET|PASSWORD)", text, flags=re.M | re.I)


def test_dockerignore_keeps_secrets_out() -> None:
    ignored = (ROOT / ".dockerignore").read_text().splitlines()
    assert ".env" in ignored
    assert "*.sqlite" in ignored


def test_env_example_names_postgres_vars() -> None:
    lines = (ROOT / ".env.example").read_text().splitlines()
    for name in ("POSTGRES_PASSWORD", "AGENT_RT_PG_PORT", "AGENT_RT_TEST_DATABASE_URL"):
        assert f"{name}=" in lines, f"{name} missing or has a value in .env.example"


def test_fresh_database_url() -> None:
    server = "postgresql://someone:placeholder@localhost:5432/postgres?sslmode=disable"
    first, second = fresh_database_url(server), fresh_database_url(server)
    assert first != second
    parts = urlsplit(first)
    assert parts.netloc == "someone:placeholder@localhost:5432"
    assert parts.query == "sslmode=disable"
    assert re.fullmatch(r"/agent_rt_test_[0-9a-f]{16}", parts.path)
    with pytest.raises(ValueError, match="postgresql://"):
        fresh_database_url("sqlite:///x.sqlite")
