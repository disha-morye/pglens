"""Read-only database access for PGLens.

PGLens only ever needs to READ statistics (pg_stat_statements, catalog
views, plans via EXPLAIN). This module enforces that in two layers:

1. Statement guard: ``assert_read_only`` rejects anything that is not a
   bare SELECT / WITH...SELECT / EXPLAIN / SHOW, strips comments and
   string literals before checking, and rejects multi-statements.
2. Server-side: connections are opened with
   ``default_transaction_read_only=on`` plus a conservative
   ``statement_timeout``.
"""

from __future__ import annotations

import re
from typing import Optional, Sequence


class ReadOnlyGuardError(Exception):
    """Raised when a statement is not permitted under the read-only policy."""


_ALLOWED_HEADS = ("select", "with", "explain", "show", "values", "table")

# Server-side functions/keywords that must never appear, even inside a
# nominally-SELECT statement (e.g. SELECT pg_terminate_backend(...)).
_FORBIDDEN_INLINE = re.compile(
    r"\b(pg_terminate_backend|pg_cancel_backend|pg_reload_conf|pg_rotate_logfile|"
    r"pg_stat_reset|pg_stat_statements_reset|set_config|pg_sleep|"
    r"nextval|setval|pg_advisory_lock|pg_advisory_unlock|dblink)\b",
    re.IGNORECASE,
)

_FORBIDDEN_HEAD = re.compile(
    r"^(insert|update|delete|merge|truncate|drop|alter|create|grant|revoke|"
    r"replace|call|do|execute|copy|vacuum|analyze|refresh|set|reset|discard|cluster|comment|"
    r"listen|notify|unlisten|security|lock)\b",
    re.IGNORECASE,
)


def strip_comments(sql: str) -> str:
    """Remove -- and /* */ comments (preserving literal text in strings is
    not needed for statement classification, so strings are handled separately
    by ``strip_literals``)."""
    no_block = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    no_line = re.sub(r"--[^\n]*", " ", no_block)
    return no_line


def strip_literals(sql: str) -> str:
    """Replace string literals ('...' and "...") with spaces."""
    return re.sub(r"'([^']|'')*'|\"([^\"]|\"\")*\"", " ", sql)


def normalize_sql(sql: str) -> str:
    return " ".join(strip_literals(strip_comments(sql)).split())


def _split_statements(sql: str) -> Sequence[str]:
    body = strip_comments(sql)
    body = strip_literals(body)
    parts = [p.strip() for p in body.split(";")]
    return [p for p in parts if p]


def assert_read_only(sql: str) -> str:
    """Validate that ``sql`` is a single read-only statement.

    Returns the original SQL unchanged. Raises ReadOnlyGuardError otherwise.
    """
    if not sql or not sql.strip():
        raise ReadOnlyGuardError("empty statement")

    statements = _split_statements(sql)
    if len(statements) != 1:
        raise ReadOnlyGuardError("multiple statements are not allowed")

    norm = statements[0].lower()
    head = norm.split(None, 1)[0] if norm else ""

    if head in ("explain",):
        # EXPLAIN is read-only, but only plain EXPLAIN of a read-only query;
        # EXPLAIN ANALYZE of a DML is still DML, so reject forbidden heads after EXPLAIN.
        inner = norm[len("explain"):].strip()
        inner = re.sub(r"^analyze\b", "", inner).strip()
        inner = re.sub(r"^\([^)]*\)\s*", "", inner).strip()
        if _FORBIDDEN_HEAD.match(inner):
            raise ReadOnlyGuardError("EXPLAIN of a write statement is not allowed")
        if _FORBIDDEN_INLINE.search(inner):
            raise ReadOnlyGuardError("forbidden function in EXPLAIN target")
        return sql

    if not any(norm.startswith(p) for p in _ALLOWED_HEADS if p != "explain"):
        raise ReadOnlyGuardError(f"statement type '{head}' is not read-only")

    if _FORBIDDEN_HEAD.match(norm):
        raise ReadOnlyGuardError("forbidden statement keyword")

    if _FORBIDDEN_INLINE.search(norm):
        raise ReadOnlyGuardError("forbidden function used in read-only statement")

    return sql


def connect(dsn: str, statement_timeout_ms: int = 30000, connect_timeout: int = 5):
    """Open a read-only psycopg connection.

    Imports psycopg lazily so tests (and doc generation) work without the
    driver installed. Raises RuntimeError if psycopg is missing.
    """
    try:
        import psycopg
    except ImportError as exc:  # pragma: no cover - depends on env
        raise RuntimeError("psycopg is not installed; run: pip install 'psycopg[binary]'") from exc

    conn = psycopg.connect(
        dsn,
        connect_timeout=connect_timeout,
        options=(
            f"-c default_transaction_read_only=on "
            f"-c statement_timeout={int(statement_timeout_ms)}"
        ),
    )
    conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    return conn


def fetch_all(conn, sql: str, params=None):
    """Execute a guarded read-only statement and return rows as dicts."""
    assert_read_only(sql)
    with conn.cursor() as cur:
        cur.execute(sql, params)
        if cur.description is None:
            return []
        columns = [desc.name for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]
