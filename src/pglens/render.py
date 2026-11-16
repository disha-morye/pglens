"""Markdown + HTML report rendering for PGLens (M5).

Combines the ranked query table, EXPLAIN plans and advisor output into a
single annotated report. All dynamic content is escaped appropriately for
each target format. The HTML output is a self-contained page (inline CSS,
no external assets) with plans tucked inside collapsible ``<details>``
blocks so long plans do not drown the summary.
"""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Iterable, Optional, Sequence

from pglens.advisor import Advice
from pglens.explain import PlanCapture
from pglens.ingest import StatRow

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _truncate(text: str, limit: int) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def build_report_context(
    summary: dict,
    ranked: Sequence[StatRow],
    advice: Sequence[Advice],
    plans: Optional[Sequence[PlanCapture]],
    *,
    by: str = "total",
    generated_at: Optional[str] = None,
) -> dict:
    """Assemble the template context used by both renderers."""
    plan_map: dict[str, PlanCapture] = {}
    plan_errors: list[dict] = []
    for cap in plans or []:
        key = cap.queryid or _truncate(cap.query, 120)
        plan_map[key] = cap
        if cap.error:
            plan_errors.append({"target": key, "error": cap.error})

    rows = []
    for i, r in enumerate(ranked, start=1):
        key = r.queryid or _truncate(r.query, 120)
        cap = plan_map.get(key)
        rows.append(
            {
                "rank": i,
                "query": r.query,
                "query_preview": _truncate(r.query, 120),
                "queryid": r.queryid,
                "calls": r.calls,
                "total_ms": r.total_ms,
                "mean_ms": r.mean_ms,
                "rows": r.rows,
                "iops": r.iops,
                "cache_hit_ratio": r.cache_hit_ratio,
                "plan": cap.plan if cap else None,
                "plan_error": cap.error if cap else None,
            }
        )

    return {
        "title": "PGLens Slow-Query Report",
        "generated_at": generated_at or _now_stamp(),
        "rank_by": by,
        "summary": summary,
        "rows": rows,
        "advice": list(advice),
        "plan_errors": plan_errors,
        "advice_counts": _count_advice(advice),
    }


def _count_advice(advice: Sequence[Advice]) -> dict:
    counts = {"high": 0, "medium": 0, "low": 0}
    for a in advice:
        counts[a.severity] = counts.get(a.severity, 0) + 1
    return counts


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def render_markdown(ctx: dict) -> str:
    """Render the assembled context as a GitHub-flavored Markdown report."""
    summary = ctx["summary"]
    lines: list[str] = []
    lines.append(f"# {ctx['title']}")
    lines.append("")
    lines.append(f"_Generated {ctx['generated_at']} · ranked by `{ctx['rank_by']}`_")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- Queries tracked: **{summary.get('queries', 0)}**")
    lines.append(f"- Total calls: **{summary.get('total_calls', 0)}**")
    lines.append(f"- Total time: **{summary.get('total_time_seconds', 0.0):.2f}s**")
    lines.append(f"- Total rows: **{summary.get('total_rows', 0)}**")
    lines.append(f"- Total disk block reads: **{summary.get('total_iops', 0)}**")
    lines.append("")
    lines.append("## Top queries")
    lines.append("")
    if ctx["rows"]:
        lines.append(
            "| # | calls | total_ms | mean_ms | rows | iops | cache_hit | query |"
        )
        lines.append(
            "|---|-------|----------|---------|------|------|-----------|-------|"
        )
        for row in ctx["rows"]:
            chr_ = row["cache_hit_ratio"]
            chr_text = f"{chr_ * 100:.1f}%" if chr_ is not None else "n/a"
            query = _md_escape_cell(row["query_preview"])
            lines.append(
                f"| {row['rank']} | {row['calls']} | {row['total_ms']:.1f} "
                f"| {row['mean_ms']:.2f} | {row['rows']} | {row['iops']} "
                f"| {chr_text} | {query} |"
            )
        lines.append("")
    else:
        lines.append("No pg_stat_statements rows captured.")
        lines.append("")

    lines.append("## Advisor recommendations")
    lines.append("")
    counts = ctx["advice_counts"]
    lines.append(
        f"_{counts.get('high', 0)} high · {counts.get('medium', 0)} medium · "
        f"{counts.get('low', 0)} low_"
    )
    lines.append("")
    if ctx["advice"]:
        lines.append("| severity | kind | target | message |")
        lines.append("|----------|------|--------|---------|")
        for a in ctx["advice"]:
            lines.append(
                f"| {a.severity} | {a.kind} | {_md_escape_cell(_truncate(str(a.target), 40))} "
                f"| {_md_escape_cell(a.message)} |"
            )
        lines.append("")
    else:
        lines.append("No recommendations — nothing matched the advisor rules.")
        lines.append("")

    plans = [row for row in ctx["rows"] if row["plan"] or row["plan_error"]]
    if plans:
        lines.append("## EXPLAIN plans")
        lines.append("")
        lines.append("<details> and raw text — plain EXPLAIN only, never ANALYZE.")
        lines.append("")
        for row in plans:
            label = row["queryid"] or _truncate(row["query_preview"], 60)
            lines.append(f"### Query {row['rank']} — `{label}`")
            lines.append("")
            if row["plan_error"]:
                lines.append(f"> Plan capture failed: {row['plan_error']}")
            else:
                lines.append("```")
                lines.append(row["plan"] or "")
                lines.append("```")
            lines.append("")
    if ctx["plan_errors"]:
        lines.append("## Plan capture failures")
        lines.append("")
        for err in ctx["plan_errors"]:
            lines.append(f"- `{err['target']}`: {err['error']}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _md_escape_cell(text: str) -> str:
    """Escape pipe characters so table cells do not break column layout."""
    return (text or "").replace("|", "\\|").replace("\n", " ")


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------


_HTML_CSS = """
:root { color-scheme: light dark; }
body { font-family: -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
       max-width: 1100px; margin: 0 auto; padding: 2rem 1.25rem;
       background: #0f172a; color: #e2e8f0; }
h1, h2, h3 { color: #f8fafc; }
h1 { border-bottom: 2px solid #334155; padding-bottom: .4rem; }
code, pre { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
table { border-collapse: collapse; width: 100%; margin: 1rem 0; font-size: .9rem; }
th, td { border: 1px solid #334155; padding: .45rem .6rem; text-align: left; }
th { background: #1e293b; }
tr:nth-child(even) td { background: #111c34; }
.badge { display: inline-block; padding: .1rem .55rem; border-radius: 999px;
         font-size: .8rem; font-weight: 700; }
.badge-high { background: #7f1d1d; color: #fecaca; }
.badge-medium { background: #7c2d12; color: #fed7aa; }
.badge-low { background: #713f12; color: #fef08a; }
.meta { color: #94a3b8; font-size: .85rem; }
details { background: #1e293b; border: 1px solid #334155; border-radius: .5rem;
          margin: .6rem 0; padding: .5rem 1rem; }
summary { cursor: pointer; font-weight: 600; color: #7dd3fc; }
pre { background: #020617; padding: .75rem; border-radius: .4rem; overflow-x: auto;
      font-size: .8rem; }
.plan-error { color: #fca5a5; }
.kpi { display: flex; flex-wrap: wrap; gap: .75rem; margin: 1rem 0; }
.kpi div { background: #1e293b; border: 1px solid #334155; border-radius: .5rem;
           padding: .6rem 1rem; min-width: 9rem; }
.kpi strong { display: block; font-size: 1.25rem; color: #f8fafc; }
"""


def render_html(ctx: dict) -> str:
    """Render the assembled context as a self-contained HTML report."""
    summary = ctx["summary"]
    e = html.escape

    kpi = (
        '<div class="kpi">'
        f"<div><strong>{e(str(summary.get('queries', 0)))}</strong>queries tracked</div>"
        f"<div><strong>{e(str(summary.get('total_calls', 0)))}</strong>total calls</div>"
        f"<div><strong>{summary.get('total_time_seconds', 0.0):.2f}s</strong>total time</div>"
        f"<div><strong>{e(str(summary.get('total_rows', 0)))}</strong>rows returned</div>"
        f"<div><strong>{e(str(summary.get('total_iops', 0)))}</strong>disk block reads</div>"
        "</div>"
    )

    table_rows = []
    for row in ctx["rows"]:
        chr_ = row["cache_hit_ratio"]
        chr_text = f"{chr_ * 100:.1f}%" if chr_ is not None else "n/a"
        table_rows.append(
            "<tr>"
            f"<td>{row['rank']}</td>"
            f"<td>{row['calls']}</td>"
            f"<td>{row['total_ms']:.1f}</td>"
            f"<td>{row['mean_ms']:.2f}</td>"
            f"<td>{row['rows']}</td>"
            f"<td>{row['iops']}</td>"
            f"<td>{e(chr_text)}</td>"
            f"<td><code>{e(row['query_preview'])}</code></td>"
            "</tr>"
        )
    table = (
        "<table><thead><tr><th>#</th><th>calls</th><th>total_ms</th><th>mean_ms</th>"
        "<th>rows</th><th>iops</th><th>cache_hit</th><th>query</th></tr></thead>"
        f"<tbody>{''.join(table_rows)}</tbody></table>"
        if table_rows
        else "<p>No pg_stat_statements rows captured.</p>"
    )

    advice_items = []
    for a in ctx["advice"]:
        sev = e(a.severity)
        advice_items.append(
            f'<li><span class="badge badge-{sev}">{sev.upper()}</span> '
            f"<strong>{e(a.kind)}</strong> — <code>{e(_truncate(str(a.target), 80))}</code><br>"
            f"{e(a.message)}</li>"
        )
    counts = ctx["advice_counts"]
    advice_html = (
        f'<p class="meta">{counts.get("high", 0)} high · {counts.get("medium", 0)} medium · '
        f'{counts.get("low", 0)} low</p><ul>{"".join(advice_items)}</ul>'
        if advice_items
        else "<p>No recommendations — nothing matched the advisor rules.</p>"
    )

    plan_blocks = []
    for row in ctx["rows"]:
        if not row["plan"] and not row["plan_error"]:
            continue
        label = row["queryid"] or _truncate(row["query_preview"], 60)
        if row["plan_error"]:
            body = f'<p class="plan-error">Plan capture failed: {e(row["plan_error"])}</p>'
        else:
            body = f"<pre>{e(row['plan'] or '')}</pre>"
        plan_blocks.append(
            f"<details><summary>Query {row['rank']} — {e(str(label))}</summary>"
            f"<p><code>{e(row['query_preview'])}</code></p>{body}</details>"
        )
    plans_html = "".join(plan_blocks) or "<p class='meta'>No plans captured.</p>"

    errors_html = ""
    if ctx["plan_errors"]:
        items = "".join(
            f"<li><code>{e(str(err['target']))}</code>: {e(err['error'])}</li>"
            for err in ctx["plan_errors"]
        )
        errors_html = f"<h2>Plan capture failures</h2><ul>{items}</ul>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(ctx['title'])}</title>
<style>{_HTML_CSS}</style>
</head>
<body>
<h1>{e(ctx['title'])}</h1>
<p class="meta">Generated {e(ctx['generated_at'])} · ranked by <code>{e(ctx['rank_by'])}</code></p>
<h2>Summary</h2>
{kpi}
<h2>Top queries</h2>
{table}
<h2>Advisor recommendations</h2>
{advice_html}
<h2>EXPLAIN plans</h2>
{plans_html}
{errors_html}
</body>
</html>
"""


def render(ctx: dict, fmt: str) -> str:
    """Render ``ctx`` in ``fmt`` (``markdown`` or ``html``)."""
    if fmt in ("markdown", "md"):
        return render_markdown(ctx)
    if fmt == "html":
        return render_html(ctx)
    raise ValueError(f"unknown report format: {fmt!r} (expected 'markdown' or 'html')")
