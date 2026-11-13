"""Tests for the `pglens report` CLI command (M2)."""

from unittest import mock

from click.testing import CliRunner

from pglens.cli import main


def _fake_row(queryid, query, calls, total, mean):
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
            "cache_hit_ratio": 0.9,
            "iops": 10,
            "rows_per_call": 10.0,
            "min_ms": mean,
            "max_ms": total,
            "blk_read_ms": 1.0,
            "blk_write_ms": 0.0,
        },
    )()


def test_report_help():
    runner = CliRunner()
    result = runner.invoke(main, ["report", "--help"])
    assert result.exit_code == 0
    assert "Rank slow queries" in result.output


def test_report_fails_on_connection_error():
    runner = CliRunner()
    with mock.patch("pglens.cli.connect", side_effect=RuntimeError("boom")):
        result = runner.invoke(main, ["report", "--dsn", "postgresql://localhost/testdb"])
    assert result.exit_code == 1
    assert "could not query" in result.output


def test_report_outputs_table():
    runner = CliRunner()

    class FakeConn:
        def close(self):
            pass

    fake_stats = [
        _fake_row("q1", "SELECT a FROM big", 10, 500.0, 50.0),
        _fake_row("q2", "SELECT b FROM big", 5, 200.0, 40.0),
    ]

    with mock.patch("pglens.cli.connect", return_value=FakeConn()), mock.patch(
        "pglens.cli.fetch_stats", return_value=fake_stats
    ):
        result = runner.invoke(main, ["report", "--dsn", "postgresql://localhost/testdb"])

    assert result.exit_code == 0
    assert "Ranking by: total" in result.output
    assert "SELECT a FROM big" in result.output


def test_report_json_output():
    runner = CliRunner()

    class FakeConn:
        def close(self):
            pass

    fake_stats = [
        _fake_row("q1", "SELECT 1", 10, 100.0, 10.0),
    ]

    with mock.patch("pglens.cli.connect", return_value=FakeConn()), mock.patch(
        "pglens.cli.fetch_stats", return_value=fake_stats
    ):
        result = runner.invoke(main, ["report", "--dsn", "postgresql://localhost/testdb", "--json"])

    assert result.exit_code == 0
    assert '"rank_by"' in result.output


def test_report_rank_by_mean():
    runner = CliRunner()

    class FakeConn:
        def close(self):
            pass

    fake_stats = [
        _fake_row("q1", "SELECT 1", 10, 100.0, 5.0),
        _fake_row("q2", "SELECT 2", 3, 30.0, 25.0),
    ]

    with mock.patch("pglens.cli.connect", return_value=FakeConn()), mock.patch(
        "pglens.cli.fetch_stats", return_value=fake_stats
    ):
        result = runner.invoke(
            main,
            ["report", "--dsn", "postgresql://localhost/testdb", "--by", "mean"],
        )

    assert result.exit_code == 0
    # q2 (mean=25.0) should rank above q1 (mean=5.0) when ranked by mean
    output = result.output
    q2_idx = output.index("SELECT 2")
    q1_idx = output.index("SELECT 1")
    assert q2_idx < q1_idx


def test_report_top_cap():
    runner = CliRunner()

    class FakeConn:
        def close(self):
            pass

    fake_stats = [_fake_row(f"q{i}", f"SELECT {i}", 1, float(i), 1.0) for i in range(20)]

    with mock.patch("pglens.cli.connect", return_value=FakeConn()), mock.patch(
        "pglens.cli.fetch_stats", return_value=fake_stats
    ):
        result = runner.invoke(
            main,
            ["report", "--dsn", "postgresql://localhost/testdb", "--top", "5"],
        )

    assert result.exit_code == 0
    # Count query previews — should be at most 5
    assert result.output.count("SELECT") <= 5


def test_report_missing_credentials():
    runner = CliRunner()
    with mock.patch.dict("os.environ", {}, clear=True):
        result = runner.invoke(main, ["report"])
    assert result.exit_code == 2
    assert "no database credentials" in result.output
