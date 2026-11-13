"""Tests for pg_stat_statements ingestion (M2)."""

import pytest

from pglens.ingest import StatRow, fetch_stats, from_raw, normalize_query, summarize


class _FakeCursor:
    def __init__(self, rows, description):
        self._rows = rows
        self._description = description

    @property
    def description(self):
        return self._description

    def execute(self, sql, params=None):
        self.executed = (sql, params)

    def fetchall(self):
        return self._rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeConn:
    def __init__(self, rows, columns, description):
        desc = []
        for name in columns:
            d = type("_D", (), {"name": name})()
            desc.append(d)
        self._cursor = _FakeCursor(rows, desc)

    def cursor(self):
        return self._cursor


def _raw_row(queryid="q1", query="SELECT * FROM t WHERE id = $1",
             calls=10, total=500.0, mean=50.0, min_=10.0, max_=200.0, rows=1000,
             hit=500, sent=100, dirtied=50, readable=50,
             lhit=5, lsent=2, ldirtied=3, lreadable=12.0, lwrite=4.0):
    return (
        ("queryid", "query", "calls", "total_exec_time", "mean_exec_time", "min_exec_time",
         "max_exec_time", "rows", "shared_blks_hit", "shared_blks_sent",
         "shared_blks_dirtied", "shared_blks_readable", "local_blks_hit",
         "local_blks_sent", "local_blks_dirtied", "local_blks_readable",
         "blk_read_time", "blk_write_time"),
        [
            (queryid, query, calls, total, mean, min_, max_, rows,
             hit, sent, dirtied, readable, lhit, lsent, ldirtied, lreadable, lwrite),
        ],
    )


def test_from_raw_handles_nulls():
    raw = {
        "queryid": "abc123",
        "query": "SELECT * FROM big_table",
        "calls": 100,
        "total_exec_time": None,
        "mean_exec_time": None,
        "min_exec_time": None,
        "max_exec_time": None,
        "rows": 0,
        "shared_blks_hit": 0,
        "shared_blks_sent": 0,
        "shared_blks_dirtied": 0,
        "shared_blks_readable": 0,
        "local_blks_hit": 0,
        "local_blks_sent": 0,
        "local_blks_dirtied": 0,
        "local_blks_readable": 0,
        "blk_read_time": None,
        "blk_write_time": None,
    }
    row = from_raw(raw)
    assert row.queryid == "abc123"
    assert row.calls == 100
    assert row.total_ms == 0.0
    assert row.cache_hit_ratio is None


def test_from_raw_parses_floats_and_ints():
    raw = {
        "queryid": "q2",
        "query": "SELECT a, b",
        "calls": 42,
        "total_exec_time": 12345.67,
        "mean_exec_time": 293.9,
        "min_exec_time": 50.0,
        "max_exec_time": 2000.0,
        "rows": 110,
        "shared_blks_hit": 1000,
        "shared_blks_sent": 250,
        "shared_blks_dirtied": 300,
        "shared_blks_readable": 300,
        "local_blks_hit": 10,
        "local_blks_sent": 5,
        "local_blks_dirtied": 8,
        "local_blks_readable": 3,
        "blk_read_time": 12.5,
        "blk_write_time": 30.0,
    }
    row = from_raw(raw)
    assert row.total_ms == 12345.67
    assert row.mean_ms == 293.9
    assert row.min_ms == 50.0
    assert row.max_ms == 2000.0
    assert row.rows == 110
    assert row.cache_hit_ratio == 1000 / 1250  # 0.8
    assert row.iops == 255
    assert row.bytes_read_estimate == 255 * 8192
    assert row.rows_per_call == 110 / 42
    assert row.blk_read_ms == 12.5
    assert row.blk_write_ms == 30.0


def test_fetch_stats_uses_read_only_guard():
    cols, rows = _raw_row()
    conn = _FakeConn(rows, cols, [None] * len(cols))
    result = fetch_stats(conn)
    assert len(result) == 1
    r = result[0]
    assert r.total_ms == 500.0
    assert r.mean_ms == 50.0
    assert r.query == "SELECT * FROM t WHERE id = $1"
    # The guard must have run — the SQL starts with SELECT and ends with ;
    sql = conn._cursor.executed[0].strip()
    assert sql.upper().startswith("SELECT")
    assert sql.strip().endswith(";")
    assert "pg_stat_statements" in sql


def test_fetch_stats_applies_limit_in_sql():
    cols, rows = _raw_row()
    conn = _FakeConn(rows, cols, [None] * len(cols))
    fetch_stats(conn, limit=5)
    sql = conn._cursor.executed[0]
    assert "LIMIT 5" in sql


def test_summarize():
    rows = [
        from_raw({
            "queryid": "q1",
            "query": "SELECT 1",
            "calls": 10,
            "total_exec_time": 100.0,
            "mean_exec_time": 10.0,
            "min_exec_time": 1.0,
            "max_exec_time": 50.0,
            "rows": 20,
            "shared_blks_hit": 10,
            "shared_blks_sent": 5,
            "shared_blks_dirtied": 0,
            "shared_blks_readable": 5,
            "local_blks_hit": 0,
            "local_blks_sent": 1,
            "local_blks_dirtied": 0,
            "local_blks_readable": 0,
            "blk_read_time": 0.0,
            "blk_write_time": 0.0,
        }),
    ]
    s = summarize(rows)
    assert s["queries"] == 1
    assert s["total_time_ms"] == 100.0
    assert s["total_time_seconds"] == 0.1
    assert s["total_calls"] == 10
    assert s["total_rows"] == 20
    assert s["total_iops"] == 6


def test_normalize_query():
    a = normalize_query("SELECT * FROM t WHERE name = 'x';")
    b = normalize_query("SELECT   * FROM t WHERE name = 'y';")
    c = normalize_query("-- comment\n SELECT * FROM t WHERE name = 'z';")
    assert a == b == c
    assert a != normalize_query("SELECT * FROM other_table")