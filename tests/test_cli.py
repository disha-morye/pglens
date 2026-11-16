from unittest import mock

import json

from click.testing import CliRunner

from pglens.cli import main
from pglens.credentials import CredentialError
from pglens.explain import PlanCapture
from pglens.ingest import StatRow


def _stat_row(queryid, query, total_ms):
    return StatRow(
        queryid=queryid, query=query, calls=1, total_ms=total_ms, mean_ms=total_ms,
        min_ms=0.0, max_ms=total_ms, rows=0, shared_blks_hit=0, shared_blks_sent=0,
        shared_blks_dirtied=0, shared_blks_readable=0, local_blks_hit=0,
        local_blks_sent=0, local_blks_dirtied=0, local_blks_readable=0,
        blk_read_ms=0.0, blk_write_ms=0.0,
    )


def _fake_conn():
    class Conn:
        def close(self):
            pass
        def execute(self, *args, **kwargs):
            pass
    return Conn()


def test_explain_writes_output_file(tmp_path):
    runner = CliRunner()
    out = tmp_path / "plans.json"
    rows = [_stat_row("q1", "SELECT 1", 100.0), _stat_row("q2", "SELECT 2", 50.0)]
    with mock.patch(
        "pglens.cli.resolve_dsn", return_value="postgresql://u:***@localhost/db"
    ), mock.patch(
        "pglens.cli.connect", return_value=_fake_conn()
    ), mock.patch(
        "pglens.cli.fetch_stats", return_value=rows
    ), mock.patch(
        "pglens.cli.capture_top_n",
        return_value=[
            PlanCapture(queryid="q1", query="SELECT 1", plan="PLAN_A"),
        ],
    ):
        result = runner.invoke(
            main,
            [
                "explain",
                "--dsn",
                "postgresql://u:***@localhost/db",
                "--top",
                "5",
                "--output",
                str(out),
            ],
        )
    assert result.exit_code == 0, result.output
    assert f"Wrote 1 plan(s) to {out}" in result.output
    payload = json.loads(out.read_text())
    assert payload[0]["queryid"] == "q1"
    assert payload[0]["plan"] == "PLAN_A"


def test_plans_diff_output(tmp_path):
    old = tmp_path / "old.json"
    new = tmp_path / "new.json"
    old.write_text(
        '[{"queryid": "q1", "query": "SELECT 1", '
        '"plan": "Seq Scan on t  (cost=0.00..2.00 rows=3 width=4)", "error": null}]'
    )
    new.write_text(
        '[{"queryid": "q1", "query": "SELECT 1", '
        '"plan": "Seq Scan on t  (cost=0.00..9.00 rows=3 width=4)", "error": null}]'
    )
    runner = CliRunner()
    result = runner.invoke(main, ["plans-diff", str(old), str(new)])
    assert result.exit_code == 0, result.output
    assert "cost_delta=7.00" in result.output
    assert "identical=False" in result.output


def test_doctor_missing_credentials():
    runner = CliRunner(env={"PGLENS_DSN": ""})
    # ensure env vars are clean
    with mock.patch.dict("os.environ", {}, clear=True):
        result = runner.invoke(main, ["doctor"])
    assert result.exit_code == 2
    assert "no database credentials" in result.output


def test_doctor_connection_failure():
    runner = CliRunner()
    with mock.patch("pglens.cli.connect", side_effect=RuntimeError("boom")):
        result = runner.invoke(main, ["doctor", "--dsn", "postgresql://u:p@localhost/db"])
    assert result.exit_code == 1
    assert "could not connect" in result.output
    assert "boom" in result.output


def test_doctor_success():
    runner = CliRunner()

    class _FakeConn:
        def close(self):
            pass

    with mock.patch("pglens.cli.connect", return_value=_FakeConn()), mock.patch(
        "pglens.cli.fetch_all", return_value=[{"version": "PostgreSQL 16.3"}]
    ):
        result = runner.invoke(main, ["doctor", "--dsn", "postgresql://u:p@localhost/db"])
    assert result.exit_code == 0
    assert "connected (read-only)" in result.output
    assert "p@localhost" not in result.output


def test_advise_help():
    runner = CliRunner()
    result = runner.invoke(main, ["advise", "--help"])
    assert result.exit_code == 0
    assert "advisor" in result.output.lower() or "recommend" in result.output.lower()
