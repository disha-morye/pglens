"""Ingestion of ``pg_stat_statements`` rows into normalized stat records.

The view is queried read-only through :func:`pglens.connection.fetch_all`.
Only the columns PGLens needs are projected so the query stays cheap even on
busy servers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


# Columns projected from pg_stat_statements. Times are in milliseconds in
# Postgres; we keep them as floats and convert to seconds only at render time.
_STATS_QUERY = """
SELECT
    queryid,
    query,
    calls,
    total_exec_time,
    mean_exec_time,
    min_exec_time,
    max_exec_time,
    rows,
    shared_blks_hit,
    shared_blks_sent,
    shared_blks_dirtied,
    shared_blks_readable,
    local_blks_hit,
    local_blks_sent,
    local_blks_dirtied,
    local_blks_readable,
    blk_read_time,
    blk_write_time
FROM pg_stat_statements
WHERE db IS NOT NULL
ORDER BY total_exec_time DESC
;
"""


@dataclass
class StatRow:
    """One normalized row from pg_stat_statements."""

    queryid: Optional[str]
    query: str
    calls: int
    total_ms: float
    mean_ms: float
    min_ms: float
    max_ms: float
    rows: int
    shared_blks_hit: int
    shared_blks_sent: int
    shared_blks_dirtied: int
    shared_blks_readable: int
    local_blks_hit: int
    local_blks_sent: int
    local_blks_dirtied: int
    local_blks_readable: int
    blk_read_ms: float
    blk_write_ms: float

    @property
    def total_seconds(self) -> float:
        return self.total_ms / 1000.0

    @property
    def mean_seconds(self) -> float:
        return self.mean_ms / 1000.0

    @property
    def cache_hit_ratio(self) -> Optional[float]:
        """Shared-block cache hit ratio (0..1), or None if no blocks touched."""
        total = self.shared_blks_hit + self.shared_blks_sent
        if total == 0:
            return None
        return self.shared_blks_hit / total

    @property
    def iops(self) -> int:
        """Total disk reads (shared + local blocks actually read from disk)."""
        return self.shared_blks_sent + self.local_blks_sent

    @property
    def iops_per_call(self) -> float:
        return self.iops / self.calls if self.calls else 0.0

    @property
    def bytes_read_estimate(self) -> int:
        """Rough bytes read from disk (8 KiB per block)."""
        return self.iops * 8192

    @property
    def rows_per_call(self) -> float:
        return self.rows / self.calls if self.calls else 0.0


def _coerce_int(value: Any) -> int:
    if value is None:
        return 0
    return int(value)


def _coerce_float(value: Any) -> float:
    if value is None:
        return 0.0
    return float(value)


def from_raw(raw: dict) -> StatRow:
    """Build a :class:`StatRow` from a raw dict row returned by fetch_all."""
    return StatRow(
        queryid=str(raw.get("queryid")) if raw.get("queryid") is not None else None,
        query=str(raw.get("query") or ""),
        calls=_coerce_int(raw.get("calls")),
        total_ms=_coerce_float(raw.get("total_exec_time")),
        mean_ms=_coerce_float(raw.get("mean_exec_time")),
        min_ms=_coerce_float(raw.get("min_exec_time")),
        max_ms=_coerce_float(raw.get("max_exec_time")),
        rows=_coerce_int(raw.get("rows")),
        shared_blks_hit=_coerce_int(raw.get("shared_blks_hit")),
        shared_blks_sent=_coerce_int(raw.get("shared_blks_sent")),
        shared_blks_dirtied=_coerce_int(raw.get("shared_blks_dirtied")),
        shared_blks_readable=_coerce_int(raw.get("shared_blks_readable")),
        local_blks_hit=_coerce_int(raw.get("local_blks_hit")),
        local_blks_sent=_coerce_int(raw.get("local_blks_sent")),
        local_blks_dirtied=_coerce_int(raw.get("local_blks_dirtied")),
        local_blks_readable=_coerce_int(raw.get("local_blks_readable")),
        blk_read_ms=_coerce_float(raw.get("blk_read_time")),
        blk_write_ms=_coerce_float(raw.get("blk_write_time")),
    )


def fetch_stats(conn, limit: Optional[int] = None) -> list[StatRow]:
    """Fetch and normalize pg_stat_statements rows, optionally capped.

    ``conn`` must be a read-only psycopg connection (see
    :func:`pglens.connection.connect`). The guard is applied by
    ``fetch_all`` inside the connection module.
    """
    rows = fetch_all_import(conn, limit=limit)
    return [from_raw(r) for r in rows]


def fetch_all_import(conn, limit: Optional[int] = None):
    """Thin wrapper so tests can monkeypatch without importing psycopg."""
    from pglens.connection import fetch_all

    sql = _STATS_QUERY
    if limit is not None:
        sql = sql.rstrip().rstrip(";") + f"\nLIMIT {int(limit)}"
    return fetch_all(conn, sql)


def summarize(rows: list[StatRow]) -> dict:
    """Aggregate stats across all ingested rows (used by the report header)."""
    total_time = sum(r.total_ms for r in rows)
    total_calls = sum(r.calls for r in rows)
    total_rows = sum(r.rows for r in rows)
    total_iops = sum(r.iops for r in rows)
    return {
        "queries": len(rows),
        "total_time_ms": total_time,
        "total_time_seconds": total_time / 1000.0,
        "total_calls": total_calls,
        "total_rows": total_rows,
        "total_iops": total_iops,
    }


def normalize_query(query: str) -> str:
    """Collapse a SQL query into a stable fingerprint for grouping.

    Whitespace, comments and string/number literals are stripped so that
    queries differing only in constants hash to the same key. This is a
    best-effort normalization — pg_stat_statements already does its own
    normalization, so this is mainly for the snapshot diff (M6).
    """
    from pglens.connection import normalize_sql

    return normalize_sql(query)