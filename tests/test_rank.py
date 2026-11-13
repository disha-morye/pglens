"""Tests for ranking algorithms (M2)."""

import pytest

from pglens.ingest import StatRow
from pglens.rank import (
    _calls_weighted_score,
    available_rankers,
    rank,
    rank_by_calls_weighted,
    rank_by_mean,
    rank_by_total,
)


def _row(queryid, query, calls=10, total_ms=100.0, mean_ms=10.0, min_ms=1.0,
         max_ms=50.0, rows=100, **extra):
    defaults = dict(
        queryid=queryid, query=query, calls=calls, total_ms=total_ms,
        mean_ms=mean_ms, min_ms=min_ms, max_ms=max_ms, rows=rows,
        shared_blks_hit=10, shared_blks_sent=2, shared_blks_dirtied=0,
        shared_blks_readable=2, local_blks_hit=0, local_blks_sent=1,
        local_blks_dirtied=0, local_blks_readable=1, blk_read_ms=0.5,
        blk_write_ms=0.2,
    )
    defaults.update(extra)
    return StatRow(**defaults)


def test_rank_by_total_sorts_by_cumulative_time():
    rows = [
        _row("b", "SELECT 2", total_ms=300.0),
        _row("a", "SELECT 1", total_ms=100.0),
        _row("c", "SELECT 3", total_ms=200.0),
    ]
    out = rank_by_total(rows)
    assert [r.queryid for r in out] == ["b", "c", "a"]


def test_rank_by_mean_sorts_by_average_call_time():
    rows = [
        _row("b", "SELECT 2", mean_ms=10.0),
        _row("a", "SELECT 1", mean_ms=50.0),
        _row("c", "SELECT 3", mean_ms=20.0),
    ]
    out = rank_by_mean(rows)
    assert [r.queryid for r in out] == ["a", "c", "b"]


def test_rank_by_calls_weighted_balances_mean_and_calls():
    # Same mean_ms, more calls => higher score.
    fast = _row("f", "SELECT 1", mean_ms=100.0, calls=1)
    hot = _row("h", "SELECT 2", mean_ms=100.0, calls=10000)
    out = rank_by_calls_weighted([fast, hot])
    assert out[0] is hot

    # Lower mean can still win if calls are much higher.
    slow = _row("s", "SELECT 3", mean_ms=500.0, calls=4)
    avg  = _row("a", "SELECT 4", mean_ms=100.0, calls=25)
    # score = mean * sqrt(calls): slow=500*2=1000, avg=100*5=500 -> slow first
    out = rank_by_calls_weighted([slow, avg])
    assert out[0] is slow


def test_rank_applies_top_cap():
    rows = [_row(str(i), f"SELECT {i}", total_ms=float(i)) for i in range(10)]
    out = rank(rows, by="total", top=3)
    assert len(out) == 3
    assert [r.queryid for r in out] == ["9", "8", "7"]


def test_rank_returns_original_length_when_no_top():
    rows = [_row(str(i), f"SELECT {i}", total_ms=float(i)) for i in range(5)]
    out = rank(rows, by="total")
    assert len(out) == 5


def test_rank_raises_on_unknown_ranker():
    rows = [_row("a", "SELECT 1", total_ms=1.0)]
    with pytest.raises(ValueError) as exc:
        rank(rows, by="not_a_ranker")
    assert "not_a_ranker" in str(exc.value)
    assert "total" in str(exc.value)


def test_rank_is_stable_with_equal_scores():
    rows = [
        _row("a", "SELECT 1", total_ms=50.0),
        _row("b", "SELECT 2", total_ms=50.0),
        _row("c", "SELECT 3", total_ms=50.0),
    ]
    out = rank(rows, by="total")
    assert [r.queryid for r in out] == ["a", "b", "c"]


def test_available_rankers():
    r = available_rankers()
    assert r == sorted(r)
    assert set(r) == {"total", "mean", "calls_weighted"}


def test_calls_weighted_scores_floats():
    # mean * sqrt(calls)
    assert _calls_weighted_score(_row("q1", "SELECT 1", calls=1, mean_ms=100.0)) == 100.0
    assert _calls_weighted_score(_row("a", "SELECT 1", calls=4, mean_ms=10.0)) == 20.0
    assert _calls_weighted_score(_row("a", "SELECT 1", mean_ms=0.0)) == 0.0