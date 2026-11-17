"""PGLens CLI entry point."""

from __future__ import annotations

import json

import click

from pglens import __version__
from pglens.connection import connect, fetch_all
from pglens.credentials import CredentialError, describe_dsn, mask_dsn, resolve_dsn
from pglens.advisor import Advice, format_advice, generate_advice
from pglens.explain import captures_to_json, captures_from_json, capture_top_n, diff_plan_files
from pglens.ingest import fetch_stats, summarize
from pglens.rank import available_rankers, rank
from pglens.render import build_report_context, render
from pglens.snapshot import build_snapshot, read_snapshot, write_snapshot, format_regressions, compare_snapshots, snapshot_to_json


@click.group(help="PGLens — Postgres slow-query reporter (read-only).")
@click.version_option(__version__, prog_name="pglens")
def main() -> None:
    pass


@main.command(help="Verify connectivity and read-only mode.")
@click.option("--dsn", default=None, help="Connection DSN (defaults to PGLENS_DSN / PG* env vars).")
def doctor(dsn: str | None) -> None:
    try:
        resolved = resolve_dsn(dsn)
    except CredentialError as exc:
        click.echo(f"[FAIL] {exc}")
        raise SystemExit(2)

    info = describe_dsn(resolved)
    target = info.get("host", "?") if isinstance(info, dict) else "?"
    db = info.get("database", "?") if isinstance(info, dict) else "?"
    click.echo(f"DSN   : {mask_dsn(resolved)}")
    click.echo(f"Target: host={target} database={db}")

    conn = None
    try:
        conn = connect(resolved)
        rows = fetch_all(conn, "SELECT version()")
        version = rows[0].get("version") if rows else "?"
        click.echo(f"Status: connected (read-only) — {version}")
    except Exception as exc:  # noqa: BLE001 - doctor should report, not traceback
        click.echo(f"[FAIL] could not connect: {exc}")
        raise SystemExit(1)
    finally:
        if conn is not None:
            conn.close()


@main.command(help="Rank slow queries from pg_stat_statements.")
@click.option("--dsn", default=None, help="Connection DSN (defaults to PGLENS_DSN / PG* env vars).")
@click.option(
    "--by",
    "by",
    type=click.Choice(available_rankers()),
    default="total",
    show_default=True,
    help="Ranking metric.",
)
@click.option("--top", type=int, default=20, show_default=True, help="Number of rows to show.")
@click.option("--limit", type=int, default=None, help="Cap rows fetched from pg_stat_statements.")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON instead of a table.")
def report(dsn: str | None, by: str, top: int, limit: int | None, as_json: bool) -> None:
    """Pull pg_stat_statements, rank by the chosen metric, print a table or JSON."""
    try:
        resolved = resolve_dsn(dsn)
    except CredentialError as exc:
        click.echo(f"[FAIL] {exc}")
        raise SystemExit(2)

    conn = None
    try:
        conn = connect(resolved)
        stats = fetch_stats(conn, limit=limit)
    except Exception as exc:  # noqa: BLE001
        click.echo(f"[FAIL] could not query pg_stat_statements: {exc}")
        raise SystemExit(1)
    finally:
        if conn is not None:
            conn.close()

    summary = summarize(stats)
    ranked = rank(stats, by=by, top=top)

    if as_json:
        payload = {
            "rank_by": by,
            "summary": summary,
            "rows": [
                {
                    "query": r.query,
                    "calls": r.calls,
                    "total_ms": r.total_ms,
                    "mean_ms": r.mean_ms,
                    "min_ms": r.min_ms,
                    "max_ms": r.max_ms,
                    "rows": r.rows,
                    "cache_hit_ratio": r.cache_hit_ratio,
                    "iops": r.iops,
                }
                for r in ranked
            ],
        }
        click.echo(json.dumps(payload, indent=2))
        return

    # Human-readable table
    click.echo(f"Ranking by: {by}  |  {summary['queries']} queries, "
               f"{summary['total_calls']} calls, "
               f"{summary['total_time_seconds']:.2f}s total")
    click.echo("-" * 78)
    click.echo(f"{'#':>3} {'calls':>7} {'total_ms':>10} {'mean_ms':>9} "
               f"{'rows':>8} {'iops':>7}  query")
    click.echo("-" * 78)
    for i, r in enumerate(ranked, start=1):
        preview = r.query.replace("\n", " ")[:60]
        click.echo(
            f"{i:>3} {r.calls:>7} {r.total_ms:>10.1f} {r.mean_ms:>9.2f} "
            f"{r.rows:>8} {r.iops:>7}  {preview}"
        )


@main.command(help="Capture EXPLAIN plans for top-N slowest queries.")
@click.option("--dsn", default=None, help="Connection DSN (defaults to PGLENS_DSN / PG* env vars).")
@click.option(
    "--by",
    "by",
    type=click.Choice(available_rankers()),
    default="total",
    show_default=True,
    help="Ranking metric.",
)
@click.option("--top", type=int, default=10, show_default=True, help="Number of queries for plans.")
@click.option("--limit", type=int, default=None, help="Cap rows fetched from pg_stat_statements.")
@click.option("--output", default=None, help="Write plans JSON to this file (else stdout).")
def explain(
    dsn: str | None,
    by: str,
    top: int,
    limit: int | None,
    output: str | None,
) -> None:
    """Capture read-only EXPLAIN plans for the top-N ranked slow queries."""
    try:
        resolved = resolve_dsn(dsn)
    except CredentialError as exc:
        click.echo(f"[FAIL] {exc}")
        raise SystemExit(2)

    conn = None
    try:
        conn = connect(resolved)
        stats = fetch_stats(conn, limit=limit)
        ranked = rank(stats, by=by, top=top)
        captures = capture_top_n(conn, ranked, top_n=top)
    except Exception as exc:  # noqa: BLE001 - report, don't traceback
        click.echo(f"[FAIL] could not capture plans: {exc}")
        raise SystemExit(1)
    finally:
        if conn is not None:
            conn.close()

    payload = captures_to_json(captures)
    if output:
        with open(output, "w", encoding="utf-8") as fh:
            fh.write(payload)
        click.echo(f"Wrote {len(captures)} plan(s) to {output}")
        return
    click.echo(payload)


@main.command(name="plans-diff", help="Diff two plan capture files produced by `pglens explain --output`.")
@click.argument("old_file")
@click.argument("new_file")
def plans_diff(old_file: str, new_file: str) -> None:
    """Show cost/rows drift and unmatched queries between two plan files."""
    try:
        with open(old_file, "r", encoding="utf-8") as fh:
            old_text = fh.read()
        with open(new_file, "r", encoding="utf-8") as fh:
            new_text = fh.read()
        old_caps = captures_from_json(old_text)
        new_caps = captures_from_json(new_text)
    except Exception as exc:  # noqa: BLE001 - report, don't traceback
        click.echo(f"[FAIL] could not read plan file(s): {exc}")
        raise SystemExit(2)

    diffs = diff_plan_files(old_caps, new_caps)
    if not diffs:
        click.echo("No plans to diff.")
        return
    for entry in diffs:
        missing = entry.get("missing_in")
        if missing:
            click.echo(f"{entry['key']}: missing in {missing}")
            continue
        summary = entry.get("summary", {})
        cost_delta = summary.get("cost_delta")
        cost_delta_text = f"{cost_delta:.2f}" if cost_delta is not None else "n/a"
        click.echo(
            f"{entry['key']}: identical={summary.get('identical')} "
            f"cost_delta={cost_delta_text} "
            f"+{summary.get('lines_added', 0)}/-{summary.get('lines_removed', 0)}"
        )


@main.command(name="snapshot", help="Save current pg_stat_statements state as a baseline snapshot.")
@click.option("--dsn", default=None, help="Connection DSN (defaults to PGLENS_DSN / PG* env vars).")
@click.option("--output", default="baseline.json", show_default=True, help="Path to write JSON snapshot.")
def snapshot(dsn: str | None, output: str) -> None:
    """Capture current stats and write a baseline snapshot to *output*."""
    try:
        resolved = resolve_dsn(dsn)
    except CredentialError as exc:
        click.echo(f"[FAIL] {exc}")
        raise SystemExit(2)

    conn = None
    try:
        conn = connect(resolved)
        stats = fetch_stats(conn)
        snapshots = build_snapshot(stats)
        with open(output, "w", encoding="utf-8") as fh:
            fh.write(snapshot_to_json(snapshots))
        click.echo(f"Snapshot saved to {output} ({len(snapshots)} queries)")
    except Exception as exc:  # noqa: BLE001 - report, don't traceback
        click.echo(f"[FAIL] could not capture snapshot: {exc}")
        raise SystemExit(1)
    finally:
        if conn is not None:
            conn.close()


def _capture_current(dsn: str | None):
    """Connect, pull stats, and return QuerySnapshot list; raise SystemExit on failure."""
    try:
        resolved = resolve_dsn(dsn)
    except CredentialError as exc:
        click.echo(f"[FAIL] {exc}")
        raise SystemExit(2)

    conn = None
    try:
        conn = connect(resolved)
        stats = fetch_stats(conn)
    except Exception as exc:  # noqa: BLE001 - report, don't traceback
        click.echo(f"[FAIL] could not capture latest stats: {exc}")
        raise SystemExit(1)
    finally:
        if conn is not None:
            conn.close()
    return build_snapshot(stats)


@main.command(name="compare", help="Compare latest run with a saved baseline snapshot.")
@click.argument("baseline", type=click.Path(exists=True))
@click.option("--dsn", default=None, help="Connection DSN (defaults to PGLENS_DSN / PG* env vars).")
@click.option("--threshold", type=float, default=20.0, show_default=True,
              help="Percent change threshold for regression detection.")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON report.")
def compare(baseline: str, dsn: str | None, threshold: float, as_json: bool) -> None:
    """Compare latest pg_stat_statements state with *baseline* snapshot."""
    try:
        baseline_snap = read_snapshot(baseline)
    except Exception as exc:  # noqa: BLE001
        click.echo(f"[FAIL] could not read baseline: {exc}")
        raise SystemExit(1)

    current_snap = _capture_current(dsn)
    report = compare_snapshots(baseline_snap, current_snap, threshold_percent=threshold)

    if as_json:
        click.echo(json.dumps(report, indent=2, default=str))
        return
    click.echo(format_regressions(report))


@main.command(name="regress", help="Exit non-zero if any regressions exist (CI gate).")
@click.argument("baseline", type=click.Path(exists=True))
@click.option("--dsn", default=None, help="Connection DSN (defaults to PGLENS_DSN / PG* env vars).")
@click.option("--threshold", type=float, default=20.0, show_default=True,
              help="Percent change threshold for regression detection.")
def regress(baseline: str, dsn: str | None, threshold: float) -> None:
    """CI gate: compare latest run with *baseline*; exit 1 when regressions exist."""
    try:
        baseline_snap = read_snapshot(baseline)
    except Exception as exc:  # noqa: BLE001
        click.echo(f"[FAIL] could not read baseline: {exc}")
        raise SystemExit(2)

    current_snap = _capture_current(dsn)
    report = compare_snapshots(baseline_snap, current_snap, threshold_percent=threshold)
    click.echo(format_regressions(report))
    if report["regressions"]:
        raise SystemExit(1)


@main.command(name="render", help="Render an annotated Markdown or HTML slow-query report.")
@click.option("--dsn", default=None, help="Connection DSN (defaults to PGLENS_DSN / PG* env vars).")
@click.option(
    "--by",
    "by",
    type=click.Choice(available_rankers()),
    default="total",
    show_default=True,
    help="Ranking metric used for the report table.",
)
@click.option("--top", type=int, default=10, show_default=True, help="Number of queries to include.")
@click.option("--limit", type=int, default=None, help="Cap rows fetched from pg_stat_statements.")
@click.option("--plans", "plans_file", default=None, help="Path to JSON plan file (skip live EXPLAIN).")
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["markdown", "html"]),
    default="markdown",
    show_default=True,
    help="Report format.",
)
@click.option("--output", default=None, help="Write the report to this file (else stdout).")
def render_report(
    dsn: str | None,
    by: str,
    top: int,
    limit: int | None,
    plans_file: str | None,
    fmt: str,
    output: str | None,
) -> None:
    """Pull stats, capture/load plans, run the advisor, emit the report."""
    try:
        resolved = resolve_dsn(dsn)
    except CredentialError as exc:
        click.echo(f"[FAIL] {exc}")
        raise SystemExit(2)

    conn = None
    try:
        conn = connect(resolved)
        stats = fetch_stats(conn, limit=limit)
        ranked = rank(stats, by=by, top=top)
        if plans_file:
            with open(plans_file, "r", encoding="utf-8") as fh:
                captures = captures_from_json(fh.read())
        else:
            captures = capture_top_n(conn, ranked, top_n=top)
    except Exception as exc:  # noqa: BLE001 - report, don't traceback
        click.echo(f"[FAIL] could not build report data: {exc}")
        raise SystemExit(1)
    finally:
        if conn is not None:
            conn.close()

    summary = summarize(stats)
    advice = generate_advice(stats, captures)
    ctx = build_report_context(summary, ranked, advice, captures, by=by)
    text = render(ctx, fmt)

    if output:
        with open(output, "w", encoding="utf-8") as fh:
            fh.write(text)
        click.echo(f"Wrote {fmt} report to {output}")
        return
    click.echo(text, nl=False)


@main.command(name="advise", help="Run rule-based advisor on pg_stat_statements + optional plans.")
@click.option("--dsn", default=None, help="Connection DSN (defaults to PGLENS_DSN / PG* env vars).")
@click.option(
    "--by",
    "by",
    type=click.Choice(available_rankers()),
    default="total",
    show_default=True,
    help="Ranking metric used to select top queries.",
)
@click.option("--top", type=int, default=10, show_default=True, help="Number of top queries to analyze.")
@click.option("--limit", type=int, default=None, help="Cap rows fetched from pg_stat_statements.")
@click.option("--plans", "plans_file", default=None, help="Path to JSON plan file (skip live EXPLAIN).")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON instead of text.")
def advise(
    dsn: str | None,
    by: str,
    top: int,
    limit: int | None,
    plans_file: str | None,
    as_json: bool,
) -> None:
    """Analyze stats (+ plans) and print index/seq-scan/bloat recommendations."""
    try:
        resolved = resolve_dsn(dsn)
    except CredentialError as exc:
        click.echo(f"[FAIL] {exc}")
        raise SystemExit(2)

    conn = None
    try:
        conn = connect(resolved)
        stats = fetch_stats(conn, limit=limit)
        if plans_file:
            with open(plans_file, "r", encoding="utf-8") as fh:
                captures = captures_from_json(fh.read())
        else:
            ranked = rank(stats, by=by, top=top)
            captures = capture_top_n(conn, ranked, top_n=top)
    except Exception as exc:  # noqa: BLE001 - report, don't traceback
        click.echo(f"[FAIL] could not analyze data: {exc}")
        raise SystemExit(1)
    finally:
        if conn is not None:
            conn.close()

    advice = generate_advice(stats, captures)
    click.echo(format_advice(advice, as_json=as_json))


if __name__ == "__main__":
    main()
