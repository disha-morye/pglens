"""Tests for EXPLAIN plan capture and diffing (M3)."""

from unittest.mock import patch

import pytest

from pglens.explain import (
    PlanCapture,
    _match_key,
    capture_plan,
    capture_top_n,
    captures_from_json,
    captures_to_json,
    diff_plans,
    extract_rows_estimate,
    extract_total_cost,
    summarize_plan_diff,
    substitute_placeholders,
)


def _fake_conn():
    return object()


def test_plan_capture_structure():
    capture = PlanCapture(queryid="1", query="SELECT 1", plan="EXPLAIN")
    assert capture.queryid == "1"
    assert capture.query == "SELECT 1"
    assert capture.plan == "EXPLAIN"
    assert capture.error is None
    assert capture.ok is True


def test_capture_plan_returns_plan_text():
    conn = _fake_conn()
    with patch("pglens.explain.fetch_all", return_value=[{"queryid": "1", "query": "SELECT 1"}]) as mocked:
        out = capture_plan(conn, "SELECT 1")
        assert out is not None
        mocked.assert_called_once()


def test_capture_top_n_returns_captures():
    class FakeRow:
        def __init__(self, queryid, query):
            self.queryid = queryid
            self.query = query

    rows = [FakeRow("q1", "SELECT 1"), FakeRow("q2", "SELECT 2")]
    conn = _fake_conn()
    with patch("pglens.explain.fetch_all", return_value=[{"plan": "P"}]) as mocked:
        captures = capture_top_n(conn, rows, top_n=2)
        assert len(captures) == 2
        assert captures[0].queryid == "q1"
        assert captures[1].queryid == "q2"
        assert mocked.call_count == 2


def test_capture_top_n_handles_error_per_query():
    class FakeRow:
        def __init__(self, queryid, query):
            self.queryid = queryid
            self.query = query

    rows = [FakeRow("q1", "SELECT 1")]

    def boom(conn, sql):
        raise RuntimeError("boom")

    conn = _fake_conn()
    with patch("pglens.explain.fetch_all", side_effect=boom):
        captures = capture_top_n(conn, rows, top_n=2)
        assert len(captures) == 1
        assert captures[0].error is not None
        assert captures[0].plan is None
        assert captures[0].ok is False


def test_diff_plans_identical_empty_diff():
    assert diff_plans("EXPLAIN SELECT 1", "EXPLAIN SELECT 1") == ""


def test_diff_plans_different_has_lines():
    diff = diff_plans("EXPLAIN SELECT 1", "EXPLAIN SELECT 2")
    assert diff
    assert "+" in diff or "-" in diff


def test_summarize_plan_diff_keys():
    summary = summarize_plan_diff("EXPLAIN SELECT 1", "EXPLAIN SELECT 2")
    assert summary["identical"] is False
    assert "old_cost" in summary
    assert "new_cost" in summary
    assert "cost_delta" in summary
    assert "lines_added" in summary
    assert "lines_removed" in summary


def test_match_key_uses_queryid():
    capture = PlanCapture(queryid="1", query="SELECT 1", plan=None)
    assert _match_key(capture) == "id:1"

    capture = PlanCapture(queryid=None, query="SELECT 1", plan=None)
    assert _match_key(capture).startswith("q:")


def test_captures_to_json_and_from_json_roundtrip():
    captures = [
        PlanCapture(queryid="1", query="SELECT 1", plan="plan1", error=None),
        PlanCapture(queryid="2", query="SELECT 2", plan="plan2", error="error2"),
    ]
    loaded = captures_from_json(captures_to_json(captures))
    assert len(loaded) == 2
    assert loaded[0].queryid == "1"
    assert loaded[0].plan == "plan1"
    assert loaded[1].error == "error2"
    assert loaded[1].plan == "plan2"


def test_substitute_placeholders_leaves_literals():
    out = substitute_placeholders("SELECT * FROM t WHERE id = $1")
    assert out == "SELECT * FROM t WHERE id = NULL"
    # String literal untouched
    assert substitute_placeholders("SELECT 'abc$1def'") == "SELECT 'abc$1def'"


def test_extract_cost_and_rows():
    plan = "EXPLAIN (FORMAT TEXT) SELECT 1;\nSeq Scan on t  (cost=1.00..10.00 rows=5 width=4)"
    cost = extract_total_cost(plan)
    rows = extract_rows_estimate(plan)
    assert cost == 10.0
    assert rows == 5