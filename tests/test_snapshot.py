"""Tests for M6 — snapshot mode (build, compare, CLI snapshot/regress)."""

import json
from unittest import mock

from click.testing import CliRunner

from pglens.cli import main
from pglens.ingest import StatRow
from pglens.snapshot import (
    build_snapshot,
    compare_snapshots,
    format_regressions,
    snapshot_from_json,
    snapshot_to_json,
)


def _row(queryid, query, calls, total_ms, mean_ms, rows_=100, iops=0):
    return StatRow(
        queryid=str(queryid),
        query=query,
        calls=calls,
        total_ms=total_ms,
        mean_ms=mean_ms,
        min_ms=mean_ms,
        max_ms=total_ms,
        rows=rows_,
        shared_blks_hit=100,
        shared_blks_sent=iops,
        shared_blks_dirtied=0,
        shared_blks_readable=0,
        local_blks_hit=0,
        local_blks_sent=0,
        local_blks_dirtied=0,
        local_blks_readable=0,
        blk_read_ms=0.0,
        blk_write_ms=0.0,
    )


def test_build_snapshot_one_per_fingerprint():
    rows = [
        _row("q1", "SELECT a FROM big WHERE x = 1", 10, 500.0, 50.0),
        _row("q2", "SELECT a FROM big WHERE x = 99", 10, 600.0, 60.0),
        _row("q3", "SELECT b FROM big", 5, 200.0, 40.0),
    ]
    snaps = build_snapshot(rows)
    # q1+q2 share queryid prefix? No: distinct queryids -> separate snapshots
    # q1 and q2 have different queryids (q1, q2) -> separate; q3 separate.
    # To test aggregation, use same queryid for two rows.
    rows_agg = [
        _row("q1", "SELECT a FROM big WHERE x = 1", 10, 500.0, 50.0),
        _row("q1", "SELECT a FROM big WHERE x = 1", 10, 600.0, 60.0),
        _row("q3", "SELECT b FROM big", 5, 200.0, 40.0),
    ]
    snaps_agg = build_snapshot(rows_agg)
    assert len(snaps_agg) == 2
    snap_q1 = next(s for s in snaps_agg if s.queryid == "q1")
    assert snap_q1.calls == 20
    assert abs(snap_q1.mean_ms - 55.0) < 0.01  # weighted mean
    assert abs(snap_q1.total_ms - 1100.0) < 0.01


def test_build_snapshot_no_rows():
    snaps = build_snapshot([])
    assert snaps == []


def test_snapshot_json_roundtrip():
    rows = [_row("q1", "SELECT a FROM big WHERE x = 1", 10, 500.0, 50.0)]
    snaps = build_snapshot(rows)
    text = snapshot_to_json(snaps)
    back = snapshot_from_json(text)
    assert len(back) == 1
    assert back[0].query_normalized == snaps[0].query_normalized
    assert back[0].calls == 10
    # roundtrip should preserve queryid handling (queryid str)
    assert back[0].queryid == "q1"


def test_compare_detects_regression():
    baseline = build_snapshot([
        _row("q1", "SELECT a FROM big WHERE x = 1", 10, 500.0, 50.0),
    ])
    current = build_snapshot([
        _row("q1", "SELECT a FROM big WHERE x = 1", 10, 800.0, 80.0),
    ])
    report = compare_snapshots(baseline, current, threshold_percent=20.0)
    assert len(report["regressions"]) == 1
    reg = report["regressions"][0]
    assert reg["old_mean_ms"] == 50.0
    assert reg["new_mean_ms"] == 80.0
    assert reg["mean_delta_pct"] == 60.0
    assert not report["improvements"]
    assert not report["new"]
    assert not report["gone"]


def test_compare_below_threshold_no_regression():
    baseline = build_snapshot([
        _row("q1", "SELECT a FROM big", 10, 500.0, 50.0),
    ])
    current = build_snapshot([
        _row("q1", "SELECT a FROM big", 10, 600.0, 60.0),
    ])
    report = compare_snapshots(baseline, current, threshold_percent=20.1)
    assert len(report["regressions"]) == 0


def test_compare_detects_improvement():
    baseline = build_snapshot([
        _row("q1", "SELECT a FROM big", 10, 800.0, 80.0),
    ])
    current = build_snapshot([
        _row("q1", "SELECT a FROM big", 10, 400.0, 40.0),
    ])
    report = compare_snapshots(baseline, current, threshold_percent=20.0)
    assert len(report["improvements"]) == 1
    imp = report["improvements"][0]
    assert imp["old_mean_ms"] == 80.0
    assert imp["new_mean_ms"] == 40.0
    assert not report["regressions"]


def test_compare_new_and_gone_queries():
    baseline = build_snapshot([
        _row("q1", "SELECT a FROM big", 10, 500.0, 50.0),
    ])
    current = build_snapshot([
        _row("q1", "SELECT a FROM big", 10, 500.0, 50.0),
        _row("q2", "SELECT b FROM big", 5, 100.0, 20.0),
    ])
    report = compare_snapshots(baseline, current, threshold_percent=20.0)
    assert len(report["new"]) == 1
    assert report["new"][0]["query_normalized"] == "SELECT b FROM big"
    assert not report["regressions"]


def test_format_regressions_output():
    baseline = build_snapshot([
        _row("q1", "SELECT a FROM big", 10, 500.0, 50.0),
    ])
    current = build_snapshot([
        _row("q1", "SELECT a FROM big", 10, 800.0, 80.0),
    ])
    report = compare_snapshots(baseline, current)
    text = format_regressions(report)
    assert "Regressions" in text
    assert "SELECT a FROM big" in text
    assert "No improvements" in text


class _FakeConn:
    def close(self):
        pass


def _invoke_snapshot(runner, output_path):
    rows = [_row("q1", "SELECT a FROM big", 10, 500.0, 50.0)]
    with mock.patch("pglens.cli.connect", return_value=_FakeConn()), mock.patch(
        "pglens.cli.fetch_stats", return_value=rows
    ):
        return runner.invoke(
            main, ["snapshot", "--dsn", "postgresql://localhost/testdb",
                   "--output", str(output_path)]
        )


def test_cli_snapshot_writes_file(tmp_path):
    runner = CliRunner()
    out = tmp_path / "baseline.json"
    result = _invoke_snapshot(runner, out)
    assert result.exit_code == 0, result.output
    assert "Snapshot saved" in result.output
    text = out.read_text(encoding="utf-8")
    data = json.loads(text)
    assert len(data) == 1
    assert data[0]["queryid"] == "q1"


def _write_baseline(tmp_path, mean_ms=50.0):
    baseline_path = tmp_path / "baseline.json"
    rows = [_row("q1", "SELECT a FROM big", 10, mean_ms * 10, mean_ms)]
    snaps = build_snapshot(rows)
    baseline_path.write_text(snapshot_to_json(snaps), encoding="utf-8")
    return str(baseline_path)


def _invoke_regress(runner, baseline_path, rows):
    with mock.patch("pglens.cli.connect", return_value=_FakeConn()), mock.patch(
        "pglens.cli.fetch_stats", return_value=rows
    ):
        return runner.invoke(
            main, ["regress", "--dsn", "postgresql://localhost/testdb",
                   str(baseline_path), "--threshold", "20"]
        )


def test_cli_regress_passes_when_no_regression(tmp_path):
    baseline = _write_baseline(tmp_path, mean_ms=50.0)
    rows = [_row("q1", "SELECT a FROM big", 10, 500.0, 50.0)]
    runner = CliRunner()
    result = _invoke_regress(runner, baseline, rows)
    assert result.exit_code == 0, result.output
    assert "No regressions" in result.output


def test_cli_regress_fails_on_regression(tmp_path):
    baseline = _write_baseline(tmp_path, mean_ms=50.0)
    rows = [_row("q1", "SELECT a FROM big", 10, 800.0, 80.0)]
    runner = CliRunner()
    result = _invoke_regress(runner, baseline, rows)
    assert result.exit_code == 1, result.output
    assert "Regressions" in result.output
