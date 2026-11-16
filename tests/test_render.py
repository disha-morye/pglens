"""Tests for Markdown/HTML report rendering (M5)."""

import json
from unittest import mock

from click.testing import CliRunner

from pglens.advisor import Advice
from pglens.cli import main
from pglens.explain import PlanCapture
from pglens.ingest import summarize
from pglens.render import build_report_context, render, render_html, render_markdown


def _fake_row(queryid, query, calls, total, mean, iops=0, rows_=100):
    return type(
        "StatRow",
        (),
        {
            "queryid": queryid,
            "query": query,
            "calls": calls,
            "total_ms": total,
            "mean_ms": mean,
            "min_ms": mean,
            "max_ms": total,
            "rows": rows_,
            "cache_hit_ratio": 0.9,
            "iops": iops,
            "rows_per_call": rows_ / calls,
            "blk_read_ms": 1.0,
            "blk_write_ms": 0.0,
        },
    )()


def _sample_data():
    stats = [
        _fake_row("q1", "SELECT a FROM big WHERE x = 1 AND y = 2", 10, 500.0, 50.0, iops=50),
        _fake_row("q2", "SELECT b FROM big", 5, 200.0, 40.0),
    ]
    plans = [
        PlanCapture(queryid="q1", query=stats[0].query,
                    plan="Seq Scan on big\n  Filter: (x = 1)"),
        PlanCapture(queryid="q2", query=stats[1].query, plan=None, error="timeout"),
    ]
    advice = [
        Advice(kind="missing_index", severity="high", target="q1",
               message="missing_index: consider adding an index"),
    ]
    return stats, plans, advice


def _ctx():
    stats, plans, advice = _sample_data()
    summary = summarize(stats)
    ranked = stats  # already ordered by total desc
    return build_report_context(summary, ranked, advice, plans, by="total")


def test_markdown_has_sections_and_plan():
    ctx = _ctx()
    md = render_markdown(ctx)
    assert "# PGLens Slow-Query Report" in md
    assert "## Summary" in md
    assert "## Top queries" in md
    assert "## Advisor recommendations" in md
    assert "## EXPLAIN plans" in md
    assert "Seq Scan on big" in md
    assert "SELECT a FROM big" in md
    assert "missing_index" in md


def test_markdown_escapes_pipe_in_table_cell():
    ctx = _ctx()
    ctx["rows"][0]["query_preview"] = "SELECT a | b FROM t"
    md = render_markdown(ctx)
    assert "SELECT a \\| b FROM t" in md


def test_markdown_plan_error_reported():
    md = render_markdown(_ctx())
    assert "Plan capture failed: timeout" in md


def test_html_has_collapsible_plans():
    html = render_html(_ctx())
    assert "<!DOCTYPE html>" in html
    assert "<details>" in html
    assert "<summary>" in html
    assert "Seq Scan on big" in html
    assert "Plan capture failed: timeout" in html


def test_html_escapes_script_tags():
    ctx = _ctx()
    ctx["rows"][0]["query"] = "SELECT 1; <script>alert(1)</script>"
    ctx["rows"][0]["query_preview"] = "SELECT 1; <script>alert(1)</script>"
    html = render_html(ctx)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_render_dispatches_formats():
    ctx = _ctx()
    assert render(ctx, "markdown").startswith("# PGLens")
    assert render(ctx, "md").startswith("# PGLens")
    assert render(ctx, "html").startswith("<!DOCTYPE html>")


def test_render_unknown_format_raises():
    try:
        render(_ctx(), "pdf")
    except ValueError as exc:
        assert "pdf" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_build_context_counts_advice():
    ctx = _ctx()
    assert ctx["advice_counts"]["high"] == 1
    assert len(ctx["rows"]) == 2
    assert ctx["rows"][0]["plan"].startswith("Seq Scan")


def _invoke_render(runner, *extra):
    fake_stats = _sample_data()[0]

    class FakeConn:
        def close(self):
            pass

    with mock.patch("pglens.cli.connect", return_value=FakeConn()), mock.patch(
        "pglens.cli.fetch_stats", return_value=fake_stats
    ), mock.patch(
        "pglens.cli.capture_top_n", return_value=_sample_data()[1]
    ):
        return runner.invoke(main, ["render", "--dsn", "postgresql://localhost/testdb", *extra])


def test_cli_render_markdown_stdout():
    runner = CliRunner()
    result = _invoke_render(runner, "--top", "2")
    assert result.exit_code == 0, result.output
    assert "# PGLens Slow-Query Report" in result.output


def test_cli_render_html_to_file(tmp_path):
    runner = CliRunner()
    out = tmp_path / "report.html"
    result = _invoke_render(runner, "--format", "html", "--output", str(out))
    assert result.exit_code == 0, result.output
    assert "Wrote html report" in result.output
    text = out.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in text
    assert "<details>" in text


def test_cli_render_uses_plans_file(tmp_path):
    runner = CliRunner()
    plans_file = tmp_path / "plans.json"
    captures = _sample_data()[1]
    plans_file.write_text(json.dumps([
        {"queryid": c.queryid, "query": c.query, "plan": c.plan, "error": c.error}
        for c in captures
    ]), encoding="utf-8")

    class FakeConn:
        def close(self):
            pass

    with mock.patch("pglens.cli.connect", return_value=FakeConn()), mock.patch(
        "pglens.cli.fetch_stats", return_value=_sample_data()[0]
    ) as fetch_mock, mock.patch(
        "pglens.cli.capture_top_n"
    ) as capture_mock:
        result = runner.invoke(
            main,
            ["render", "--dsn", "postgresql://localhost/testdb",
             "--plans", str(plans_file), "--format", "markdown"],
        )
    assert result.exit_code == 0, result.output
    capture_mock.assert_not_called()
    assert fetch_mock.called
