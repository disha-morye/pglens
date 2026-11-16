"""Tests for the advisor module (M4)."""

import json
from unittest import mock

from pglens.advisor import (
    Advice,
    _extract_table_names,
    detect_missing_indexes,
    detect_seq_scans,
    estimate_table_bloat,
    format_advice,
    generate_advice,
)
from pglens.ingest import StatRow
from pglens.explain import PlanCapture


def _fake_row(queryid, query, calls, total, mean, iops=2000):
    return type(
        "StatRow",
        (),
        {
            "queryid": queryid,
            "query": query,
            "calls": calls,
            "total_ms": total,
            "mean_ms": mean,
            "rows": 100,
            "shared_blks_hit": 10,
            "shared_blks_sent": 0,
            "shared_blks_dirtied": 0,
            "shared_blks_readable": 0,
            "local_blks_hit": 0,
            "local_blks_sent": 0,
            "local_blks_dirtied": 0,
            "local_blks_readable": 0,
            "blk_read_ms": 0,
            "blk_write_ms": 0,
            "iops": iops,
            "iops_per_call": 20.0,
            "bytes_read_estimate": 2000 * 8192,
            "rows_per_call": 10.0,
        },
    )()


def test_detect_seq_scans():
    plans = [
        PlanCapture(queryid="q1", query="SELECT * FROM t", plan="Seq Scan on t"),
        PlanCapture(queryid="q2", query="SELECT * FROM t", plan="Index Scan on t_idx"),
    ]
    result = detect_seq_scans(plans)
    assert len(result) == 1
    assert result[0].kind == "seq_scan"
    assert result[0].severity == "medium"
    assert result[0].target == "q1"
    assert result[0].message.startswith("Sequential scan on table 't'")
    assert result[0].detail["table"] == "t"
    assert result[0].detail["has_index_scan"] is False


def test_detect_missing_indexes():
    rows = [
        _fake_row("q1", "SELECT * FROM t WHERE a=1 AND b=2", 100, 5000, 50),
        _fake_row("q2", "SELECT * FROM t", 10, 50, 5),
    ]
    plans = [
        PlanCapture(queryid="q1", query="SELECT * FROM t WHERE a=1 AND b=2", plan="Seq Scan on t WHERE a=1 AND b=2"),
        PlanCapture(queryid="q2", query="SELECT * FROM t", plan="Index Scan on t_idx WHERE a=1"),
    ]
    result = detect_missing_indexes(rows, plans, min_total_ms=1000, min_calls=10)
    assert len(result) == 1
    assert result[0].kind == "missing_index"
    assert result[0].severity == "high"
    assert result[0].target == "q1"
    assert "missing_index" in result[0].message


def test_estimate_table_bloat():
    rows = [
        _fake_row("q1", "SELECT * FROM big_table", 10, 1000, 100),
    ]
    result = estimate_table_bloat(rows)
    assert len(result) == 1
    advice = result[0]
    assert advice.kind == "bloat"
    assert advice.severity == "high"
    assert "big_table" in advice.target
    assert advice.message.startswith("Table 'big_table' shows")


def test_extract_table_names():
    query = "SELECT * FROM main JOIN other ON main.id = other.id"
    tables = _extract_table_names(query)
    assert tables == ["main", "other"]

    query2 = "FROM schema.table WHERE x = 1"
    tables2 = _extract_table_names(query2)
    assert tables2 == ["schema.table"]


def test_generate_advice():
    rows = [
        _fake_row("q1", "SELECT * FROM t", 100, 5000, 50, iops=2000),
        _fake_row("q2", "SELECT * FROM t2", 1, 100, 100, iops=0),
    ]
    plans = [
        PlanCapture(queryid="q1", query="SELECT * FROM t", plan="Seq Scan on t WHERE a=1"),
        PlanCapture(queryid="q2", query="SELECT * FROM t2", plan="Index Scan on t2_idx WHERE b=1"),
    ]
    advice = generate_advice(rows, plans)
    kinds = {a.kind for a in advice}
    assert "missing_index" in kinds
    assert "seq_scan" in kinds
    assert "bloat" in kinds


def test_format_advice_text():
    advice = [
        Advice("missing_index", "high", "q1", "Need index", {"detail": {"detail": "stuff"}}),
        Advice("seq_scan", "medium", "q2", "Seq scan", {"detail": {"detail": "info"}}),
    ]
    text = format_advice(advice, as_json=False)
    assert "[HIGH] missing_index" in text
    assert "[MEDIUM] seq_scan" in text


def test_format_advice_json():
    advice = [
        Advice("missing_index", "high", "q1", "Need index", {"detail": {"detail": "stuff"}}),
    ]
    text = format_advice(advice, as_json=True)
    data = json.loads(text)
    assert data[0]["kind"] == "missing_index"
    assert data[0]["severity"] == "high"
    assert data[0]["target"] == "q1"


if __name__ == "__main__":
    test_detect_seq_scans()
    test_detect_missing_indexes()
    test_estimate_table_bloat()
    test_extract_table_names()
    test_generate_advice()
    test_format_advice_text()
    test_format_advice_json()
    print("All advisor tests passed")
