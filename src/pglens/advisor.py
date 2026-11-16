"""Rule-based advisor for slow-query analysis (M4).

Analyzes ``pg_stat_statements`` rows together with captured EXPLAIN plans
to emit actionable recommendations: missing-index heuristics, sequential-scan
flags, and rough table-bloat estimates. All functions operate on in-memory
data structures so they are fully unit-testable without a live Postgres
connection.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from pglens.explain import PlanCapture
from pglens.ingest import StatRow

_SEQ_SCAN_RE = re.compile(r"Seq Scan on (\S+)", re.IGNORECASE)
_INDEX_SCAN_RE = re.compile(r"(Index|Bitmap|Index Only) Scan", re.IGNORECASE)
_WHERE_RE = re.compile(r"\bWHERE\b\s+(.+?)(?:GROUP|ORDER|LIMIT|HAVING|$)", re.IGNORECASE | re.DOTALL)
_TABLE_RE = re.compile(r"\b(?:FROM|JOIN)\s+([\w.]+)", re.IGNORECASE)


@dataclass
class Advice:
    """A single recommendation produced by the advisor."""

    kind: str  # 'missing_index', 'seq_scan', 'bloat'
    severity: str  # 'high', 'medium', 'low'
    target: str  # query id or table name
    message: str
    detail: dict = field(default_factory=dict)


def detect_seq_scans(plans: Iterable[PlanCapture], top_n: int | None = None) -> list[Advice]:
    """Flag EXPLAIN plans that use a sequential scan on a table.

    A sequential scan is flagged when the plan text contains ``Seq Scan on``
    for a table. Severity is ``low`` when an index scan also appears
    (hybrid plan), otherwise ``medium``.
    """
    results: list[Advice] = []
    plan_list = list(plans)
    if top_n is not None:
        plan_list = plan_list[:top_n]
    for cap in plan_list:
        plan = cap.plan or ""
        m = _SEQ_SCAN_RE.search(plan)
        if not m:
            continue
        table = m.group(1)
        has_index = _INDEX_SCAN_RE.search(plan) is not None
        severity = "low" if has_index else "medium"
        results.append(
            Advice(
                kind="seq_scan",
                severity=severity,
                target=cap.queryid or cap.query[:80],
                message=f"Sequential scan on table '{table}' — consider an index",
                detail={
                    "table": table,
                    "queryid": cap.queryid,
                    "has_index_scan": has_index,
                    "query_preview": cap.query[:120],
                },
            )
        )
    return results


def detect_missing_indexes(
    stats: Iterable[StatRow],
    plans: Iterable[PlanCapture] | None = None,
    min_total_ms: float = 1000.0,
    min_calls: int = 10,
) -> list[Advice]:
    """Heuristic: flag slow, frequently-called queries as missing-index candidates.

    A query is flagged when its cumulative time exceeds ``min_total_ms`` AND
    it has been called at least ``min_calls`` times. When a matching plan is
    available, severity rises if the plan shows a Seq Scan and/or the query
    has multiple equality predicates in its WHERE clause.
    """
    results: list[Advice] = []
    plan_map: dict[str, str] = {}
    if plans is not None:
        for cap in plans:
            if cap.queryid:
                plan_map[cap.queryid] = cap.plan or ""

    for row in stats:
        if row.total_ms < min_total_ms or row.calls < min_calls:
            continue

        plan_text = plan_map.get(row.queryid, "")
        has_seq_scan = bool(_SEQ_SCAN_RE.search(plan_text))
        where_clause = _WHERE_RE.search(row.query)
        multi_predicate = where_clause and len(re.findall(r"\b=\s*", where_clause.group(1))) > 1

        if has_seq_scan and multi_predicate:
            severity = "high"
        elif has_seq_scan or multi_predicate:
            severity = "medium"
        else:
            severity = "low"

        results.append(
            Advice(
                kind="missing_index",
                severity=severity,
                target=row.queryid or row.query[:80],
                message=(
                    f"missing_index: Query called {row.calls}x with "
                    f"{row.total_ms:.0f}ms total time — consider adding an index on filtered columns"
                ),
                detail={
                    "queryid": row.queryid,
                    "calls": row.calls,
                    "total_ms": row.total_ms,
                    "mean_ms": row.mean_ms,
                    "has_seq_scan": has_seq_scan,
                    "multi_predicate_where": multi_predicate,
                    "query_preview": row.query[:120],
                },
            )
        )
    return results


def estimate_table_bloat(rows: Iterable[StatRow]) -> list[Advice]:
    """Rough table-bloat estimate from block-read statistics.

    For each query we estimate bloat as the ratio of disk blocks actually
    read (``iops``) to blocks that would be read if all rows fit in cache
    (``rows`` / typical rows-per-block). This is a *heuristic* signal only:
    tables where disk reads far exceed expected page reads are flagged.

    Returns advice entries keyed by table-like tokens found in the query.
    """
    results: list[Advice] = []
    seen_tables: set[str] = set()

    for row in rows:
        if row.iops == 0:
            continue
        tables = _extract_table_names(row.query)
        for table in tables:
            if table in seen_tables:
                continue
            seen_tables.add(table)
            expected_blocks = max(1, row.rows // 100 + 1)
            actual_blocks = row.iops
            bloat_ratio = actual_blocks / expected_blocks if expected_blocks else 0.0

            if bloat_ratio > 10:
                severity = "high"
            elif bloat_ratio > 5:
                severity = "medium"
            else:
                continue

            results.append(
                Advice(
                    kind="bloat",
                    severity=severity,
                    target=table,
                    message=(
                        f"Table '{table}' shows {actual_blocks} blocks read vs "
                        f"{expected_blocks} expected (ratio {bloat_ratio:.1f}x) — "
                        f"possible bloat, consider VACUUM/ANALYZE"
                    ),
                    detail={
                        "table": table,
                        "queryid": row.queryid,
                        "blocks_read": actual_blocks,
                        "blocks_expected": expected_blocks,
                        "bloat_ratio": round(bloat_ratio, 2),
                        "query_preview": row.query[:120],
                    },
                )
            )
    return results


def _extract_table_names(query: str) -> list[str]:
    """Best-effort extraction of table identifiers from FROM/JOIN clauses."""
    tables: list[str] = []
    for m in re.finditer(_TABLE_RE, query):
        name = m.group(1).strip("\"'")
        if name and name not in tables:
            tables.append(name)
    return tables


def generate_advice(
    stats: Iterable[StatRow],
    plans: Iterable[PlanCapture] | None = None,
) -> list[Advice]:
    """Run all advisor rules and return combined advice sorted by severity.

    Order: high > medium > low; within same severity, missing_index first.
    """
    advice: list[Advice] = []
    advice.extend(detect_missing_indexes(stats, plans))
    advice.extend(detect_seq_scans(plans or []))
    advice.extend(estimate_table_bloat(stats))

    sev_order = {"high": 0, "medium": 1, "low": 2}
    kind_order = {"missing_index": 0, "seq_scan": 1, "bloat": 2}
    advice.sort(key=lambda a: (sev_order.get(a.severity, 99), kind_order.get(a.kind, 99)))
    return advice


def format_advice(advice: list[Advice], as_json: bool = False) -> str:
    """Render advice as a human-readable table or JSON."""
    if as_json:
        import json

        return json.dumps(
            [
                {
                    "kind": a.kind,
                    "severity": a.severity,
                    "target": a.target,
                    "message": a.message,
                    "detail": a.detail,
                }
                for a in advice
            ],
            indent=2,
        )

    if not advice:
        return "No optimization recommendations found."

    lines = ["PGLens Advisor — recommendations", "=" * 50]
    for a in advice:
        lines.append(f"[{a.severity.upper()}] {a.kind}: {a.target}")
        lines.append(f"  {a.message}")
        if a.detail:
            for k, v in a.detail.items():
                lines.append(f"    {k}: {v}")
        lines.append("-" * 50)
    return "\n".join(lines)
