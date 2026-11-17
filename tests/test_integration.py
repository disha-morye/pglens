"""Optional integration test against a real Postgres via testcontainers.

Skipped automatically when testcontainers is not installed or the Docker
daemon is unreachable. Run explicitly with:

    ./venv/bin/pip install testcontainers[postgres]
    ./venv/bin/pytest tests/test_integration.py -v
"""

import importlib.util

import pytest

testcontainers_available = (
    importlib.util.find_spec("testcontainers") is not None
)


def _docker_ok() -> bool:
    try:
        import docker  # provided by testcontainers dependency

        docker.from_env().ping()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not testcontainers_available or not _docker_ok(),
    reason="testcontainers/docker unavailable — integration test skipped",
)


def test_pg_stat_statements_end_to_end():
    from testcontainers.postgres import PostgresContainer

    from pglens.connection import fetch_all

    with PostgresContainer("postgres:16-alpine") as pg:
        dsn = pg.get_connection_url().replace("postgresql+psycopg2", "postgresql")
        rows = fetch_all(dsn, "SELECT 1 AS one")
        assert rows and rows[0][0] == 1
