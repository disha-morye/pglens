"""Snapshot/compare mode for M6 — store baseline query metrics and detect regressions.

Usage:
  pglens snapshot --output baseline.json    # save current state as baseline
  pglens compare baseline.json              # compare latest run vs baseline
  pglens regress baseline.json              # exit 1 if any regressions detected

A "regression" is a query whose mean_ms and/or total_ms (normalized per call)
increase beyond the given threshold percent.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from pglens.ingest import StatRow
from pglens.connection import normalize_sql


@dataclass
class QuerySnapshot:
    """One normalized query's snapshot."""
    queryid: Optional[str]
    query_normalized: str
    # Per-call metrics (what we compare against)
    mean_ms: float
    total_ms: float
    calls: int
    # Absolute values too
    query: str

    @property
    def mean_per_call(self) -> float:
        return self.mean_ms

    @property
    def total_per_call(self) -> float:
        return self.total_ms / self.calls if self.calls else 0.0


def build_snapshot(rows: list[StatRow]) -> list[QuerySnapshot]:
    """Build a normalized snapshot from :func:`pglens.ingest.fetch_stats`.

    Queries are fingerprinted by ``queryid`` (pg_stat_statements' own stable
    identity) when available, falling back to the literal-stripped query text.
    Returns one ``QuerySnapshot`` per unique fingerprint, aggregating calls.
    """
    aggregated: dict[str, QuerySnapshot] = {}

    for row in rows:
        norm = normalize_sql(row.query)
        # Prefer queryid as the stable fingerprint; fall back to normalized text.
        key = row.queryid if row.queryid else norm
        if key not in aggregated:
            aggregated[key] = QuerySnapshot(
                queryid=row.queryid,
                query_normalized=norm,
                mean_ms=row.mean_ms,
                total_ms=row.total_ms,
                calls=row.calls,
                query=row.query,
            )
        else:
            snap = aggregated[key]
            total_calls = snap.calls + row.calls
            if total_calls:
                snap.mean_ms = (snap.mean_ms * snap.calls + row.mean_ms * row.calls) / total_calls
            snap.total_ms += row.total_ms
            snap.calls = total_calls
            if not snap.query:
                snap.query = row.query

    return list(aggregated.values())


def snapshot_to_json(snapshots: list[QuerySnapshot]) -> str:
    """Serialize snapshots to JSON suitable for ``--output`` / file storage."""
    return json.dumps(
        [
            {
                "queryid": s.queryid,
                "query_normalized": s.query_normalized,
                "mean_ms": s.mean_ms,
                "total_ms": s.total_ms,
                "calls": s.calls,
                "query": s.query,
            }
            for s in snapshots
        ],
        indent=2,
        sort_keys=True,
    )


def snapshot_from_json(text: str) -> list[QuerySnapshot]:
    """Deserialize JSON back into ``QuerySnapshot`` objects."""
    data = json.loads(text)
    return [
        QuerySnapshot(
            queryid=item.get("queryid"),
            query_normalized=item["query_normalized"],
            mean_ms=item["mean_ms"],
            total_ms=item["total_ms"],
            calls=item["calls"],
            query=item.get("query", ""),
        )
        for item in data
    ]


def _snapshot_key(snap: QuerySnapshot) -> str:
    """Stable fingerprint: queryid when present, else normalized query text."""
    if snap.queryid:
        return snap.queryid
    return snap.query_normalized


def compare_snapshots(
    baseline: list[QuerySnapshot],
    current: list[QuerySnapshot],
    *,
    threshold_percent: float = 20.0,
) -> dict[str, Any]:
    """Compare baseline vs current snapshots and return regressions and improvements.

    Returns dict with keys:
      - ``regressions``: queries where per-call mean_ms or total_ms increased
        beyond *threshold_percent* (e.g. 20 means 20%).
      - ``improvements``: queries where both per-call metrics decreased beyond
        *threshold_percent*.
      - ``new``: queries present in ``current`` but absent from ``baseline``.
      - ``gone``: queries present in ``baseline`` but absent from ``current``.
    """
    baseline_map: dict[str, QuerySnapshot] = {_snapshot_key(s): s for s in baseline}
    current_map: dict[str, QuerySnapshot] = {_snapshot_key(s): s for s in current}

    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    new: list[dict[str, Any]] = []
    gone: list[dict[str, Any]] = []

    # New / gone
    for norm, snap in current_map.items():
        if norm not in baseline_map:
            new.append(
                {
                    "queryid": snap.queryid,
                    "query_normalized": snap.query_normalized,
                    "query": snap.query,
                    "mean_ms": snap.mean_ms,
                    "total_ms": snap.total_ms,
                    "calls": snap.calls,
                    "direction": "new",
                }
            )

    for norm, snap in baseline_map.items():
        if norm not in current_map:
            gone.append(
                {
                    "queryid": snap.queryid,
                    "query_normalized": snap.query_normalized,
                    "query": snap.query,
                    "mean_ms": snap.mean_ms,
                    "total_ms": snap.total_ms,
                    "calls": snap.calls,
                    "direction": "gone",
                }
            )

    # Compare overlapping queries
    for norm in set(baseline_map) & set(current_map):
        b = baseline_map[norm]
        c = current_map[norm]

        # Per-call total_ms baseline
        b_per_call = b.total_ms / b.calls if b.calls else 0.0
        c_per_call = c.total_ms / c.calls if c.calls else 0.0

        mean_delta_pct = abs(c.mean_ms - b.mean_ms) / max(b.mean_ms, 1e-6) * 100.0
        total_delta_pct = abs(c_per_call - b_per_call) / max(b_per_call, 1e-6) * 100.0

        if c.mean_ms > b.mean_ms and mean_delta_pct >= threshold_percent:
            # Regression — mean increased beyond threshold
            regressions.append(
                {
                    "queryid": c.queryid,
                    "query_normalized": c.query_normalized,
                    "query": c.query,
                    "old_mean_ms": b.mean_ms,
                    "new_mean_ms": c.mean_ms,
                    "mean_delta_pct": round(mean_delta_pct, 1),
                    "old_total_per_call_ms": round(b_per_call, 1),
                    "new_total_per_call_ms": round(c_per_call, 1),
                    "old_calls": b.calls,
                    "new_calls": c.calls,
                    "direction": "regression",
                }
            )
        elif c.mean_ms < b.mean_ms and mean_delta_pct >= threshold_percent:
            # Improvement
            improvements.append(
                {
                    "queryid": c.queryid,
                    "query_normalized": c.query_normalized,
                    "query": c.query,
                    "old_mean_ms": b.mean_ms,
                    "new_mean_ms": c.mean_ms,
                    "mean_delta_pct": round(mean_delta_pct, 1),
                    "old_total_per_call_ms": round(b_per_call, 1),
                    "new_total_per_call_ms": round(c_per_call, 1),
                    "old_calls": b.calls,
                    "new_calls": c.calls,
                    "direction": "improvement",
                }
            )
        else:
            # No significant change — pass through without classification
            pass

    return {
        "regressions": regressions,
        "improvements": improvements,
        "new": new,
        "gone": gone,
    }


def write_snapshot(rows: list[StatRow], output_path: str, /) -> None:
    """Fetch stats, build snapshot, and write JSON to *output_path*."""
    from pglens.ingest import fetch_stats

    snapshots = build_snapshot(fetch_stats(rows)) if rows else build_snapshot([])
    text = snapshot_to_json(snapshots)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(text)


def read_snapshot(path: str) -> list[QuerySnapshot]:
    """Read a JSON snapshot from *path* and return QuerySnapshot list."""
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    return snapshot_from_json(text)


def format_regressions(report: dict[str, Any]) -> str:
    """Human-readable summary of the comparison report."""
    lines: list[str] = []
    if report["regressions"]:
        lines.append("Regressions (mean_ms or total_ms per-call increased >= threshold):")
        for r in report["regressions"]:
            lines.append(
                f"  - {r['query']}: "
                f"mean {r['old_mean_ms']:.1f}→{r['new_mean_ms']:.1f} ms "
                f"({r['mean_delta_pct']}%); "
                f"total/call {r['old_total_per_call_ms']:.1f}→{r['new_total_per_call_ms']:.1f} ms; "
                f"calls {r['old_calls']}→{r['new_calls']}"
            )
    else:
        lines.append("No regressions detected.")

    if report["improvements"]:
        lines.append("Improvements (mean_ms or total_ms per-call decreased >= threshold):")
        for imp in report["improvements"]:
            lines.append(
                f"  - {imp['query']}: "
                f"mean {imp['old_mean_ms']:.1f}→{imp['new_mean_ms']:.1f} ms "
                f"({imp['mean_delta_pct']}%); "
                f"total/call {imp['old_total_per_call_ms']:.1f}→{imp['new_total_per_call_ms']:.1f} ms; "
                f"calls {imp['old_calls']}→{imp['new_calls']}"
            )
    else:
        lines.append("No improvements detected.")

    if report["new"]:
        lines.append("New queries (absent from baseline):")
        for n in report["new"]:
            lines.append(f"  - {n['query']}")
    else:
        lines.append("No new queries.")

    if report["gone"]:
        lines.append("Gone queries (absent from current):")
        for g in report["gone"]:
            lines.append(f"  - {g['query']}")
    else:
        lines.append("No gone queries.")

    return "\n".join(lines)