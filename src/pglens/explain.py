"""EXPLAIN plan capture and diffing for top-N slow queries (M3).

PGLens works read-only, so only plain ``EXPLAIN`` is used — never
``EXPLAIN ANALYZE`` (it *executes* the statement). Parameter placeholders
(``$1``, ``$2`` ...) emitted by server-side binding are substituted with
``NULL`` *outside* string literals so the planner can produce a plan.
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from pglens.connection import fetch_all

_PLACEHOLDER = re.compile(r"\$\d+")
_COST_RE = re.compile(r"cost=(\d+(?:\.\d+)?)\.\.(\d+(?:\.\d+)?)")
_ROWS_RE = re.compile(r"rows=(\d+)")


# ---------------------------------------------------------------------------
# Placeholder substitution
# ---------------------------------------------------------------------------

def substitute_placeholders(query: str) -> str:
    """Replace ``$N`` placeholders with ``NULL`` outside quoted regions.

    String literals (``'...'``), quoted identifiers (``"..."``) and
    dollar-quoted bodies are left untouched so the substituted query stays
    syntactically valid.
    """
    out: list[str] = []
    i = 0
    n = len(query)
    while i < n:
        ch = query[i]

        # single-quoted literal ('' is the escape)
        if ch == "'":
            j = i + 1
            while j < n:
                if query[j] == "'":
                    if j + 1 < n and query[j + 1] == "'":
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            out.append(query[i:j])
            i = j
            continue

        # double-quoted identifier ("" is the escape)
        if ch == '"':
            j = i + 1
            while j < n:
                if query[j] == '"':
                    if j + 1 < n and query[j + 1] == '"':
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            out.append(query[i:j])
            i = j
            continue

        # dollar-quoted literal: $$...$$ or $tag$...$tag$
        if ch == "$":
            m = re.match(r"\$[A-Za-z_]*\$", query[i:])
            if m:
                tag = m.group(0)
                end = query.find(tag, i + len(tag))
                if end == -1:
                    out.append(query[i:])
                    i = n
                else:
                    out.append(query[i:end + len(tag)])
                    i = end + len(tag)
                continue

        m = _PLACEHOLDER.match(query, i)
        if m:
            out.append("NULL")
            i = m.end()
            continue

        out.append(ch)
        i += 1
    return "".join(out)


# ---------------------------------------------------------------------------
# Plan capture
# ---------------------------------------------------------------------------

@dataclass
class PlanCapture:
    """Result of capturing a plan for one pg_stat_statements entry."""

    queryid: Optional[str]
    query: str
    plan: Optional[str]
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.plan is not None


def capture_plan(conn, query: str) -> str:
    """Return the text-format EXPLAIN plan for ``query``.

    Never executes the statement (no ANALYZE). Raises on connection/SQL
    errors — callers use :func:`capture_top_n` to collect errors per query.
    """
    explain_sql = f"EXPLAIN (FORMAT TEXT) {substitute_placeholders(query)}"
    rows = fetch_all(conn, explain_sql)
    if not rows:
        return ""
    return "\n".join(str(next(iter(row.values()))) for row in rows)


def capture_top_n(conn, rows: Iterable[Any], top_n: int = 5) -> list[PlanCapture]:
    """Capture plans for the first ``top_n`` ranked rows.

    ``rows`` are objects with ``query``/``queryid`` attributes (StatRow).
    A failing EXPLAIN yields a PlanCapture with ``error`` set instead of
    aborting the remaining captures.
    """
    captures: list[PlanCapture] = []
    for r in list(rows)[:top_n]:
        queryid = getattr(r, "queryid", None)
        query = getattr(r, "query", "")
        try:
            plan = capture_plan(conn, query)
            captures.append(PlanCapture(queryid=queryid, query=query, plan=plan))
        except Exception as exc:  # noqa: BLE001 - per-query failure is data, not fatal
            captures.append(PlanCapture(queryid=queryid, query=query, plan=None, error=str(exc)))
    return captures


# ---------------------------------------------------------------------------
# Diffing
# ---------------------------------------------------------------------------

def diff_plans(old_plan: str, new_plan: str, *, old_label: str = "plan A",
               new_label: str = "plan B") -> str:
    """Unified text diff between two EXPLAIN plans (empty when identical)."""
    old_lines = (old_plan or "").splitlines()
    new_lines = (new_plan or "").splitlines()
    diff = difflib.unified_diff(old_lines, new_lines,
                                fromfile=old_label, tofile=new_label,
                                lineterm="")
    return "\n".join(diff)


def extract_total_cost(plan: str) -> Optional[float]:
    """Cost of the topmost (first) node in a text EXPLAIN plan."""
    m = _COST_RE.search(plan or "")
    return float(m.group(2)) if m else None


def extract_rows_estimate(plan: str) -> Optional[int]:
    """Row estimate of the topmost (first) node in a text EXPLAIN plan."""
    m = _ROWS_RE.search(plan or "")
    return int(m.group(1)) if m else None


def summarize_plan_diff(old_plan: str, new_plan: str) -> dict:
    """Structured summary of a plan diff: cost/rows drift + line counts."""
    d = diff_plans(old_plan, new_plan)
    added = sum(1 for l in d.splitlines() if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in d.splitlines() if l.startswith("-") and not l.startswith("---"))
    old_cost = extract_total_cost(old_plan)
    new_cost = extract_total_cost(new_plan)
    old_rows = extract_rows_estimate(old_plan)
    new_rows = extract_rows_estimate(new_plan)
    return {
        "identical": (old_plan or "").strip() == (new_plan or "").strip(),
        "old_cost": old_cost,
        "new_cost": new_cost,
        "cost_delta": (new_cost - old_cost) if old_cost is not None and new_cost is not None else None,
        "old_rows_est": old_rows,
        "new_rows_est": new_rows,
        "lines_added": added,
        "lines_removed": removed,
    }


# ---------------------------------------------------------------------------
# Serialization (for --save / plans-diff)
# ---------------------------------------------------------------------------

def captures_to_json(captures: list[PlanCapture]) -> str:
    payload = [
        {"queryid": c.queryid, "query": c.query, "plan": c.plan, "error": c.error}
        for c in captures
    ]
    return json.dumps(payload, indent=2)


def captures_from_json(text: str) -> list[PlanCapture]:
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("plan file must contain a JSON list")
    out: list[PlanCapture] = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("each plan entry must be an object")
        out.append(PlanCapture(
            queryid=item.get("queryid"),
            query=item.get("query", ""),
            plan=item.get("plan"),
            error=item.get("error"),
        ))
    return out


def _match_key(capture: PlanCapture) -> str:
    if capture.queryid:
        return f"id:{capture.queryid}"
    return "q:" + " ".join((capture.query or "").split())


def diff_plan_files(old: list[PlanCapture], new: list[PlanCapture]) -> list[dict]:
    """Pair plans across two capture sets (by queryid, else normalized query).

    Returns one dict per matched pair: ``{key, old_plan, new_plan, summary}``.
    Unmatched entries are reported with ``missing_in`` set to 'old' or 'new'.
    """
    old_map = {_match_key(c): c for c in old}
    new_map = {_match_key(c): c for c in new}
    results: list[dict] = []
    for key in sorted(set(old_map) | set(new_map)):
        o = old_map.get(key)
        n = new_map.get(key)
        if o is None:
            results.append({"key": key, "missing_in": "old", "new_plan": n.plan if n else None})
            continue
        if n is None:
            results.append({"key": key, "missing_in": "new", "old_plan": o.plan})
            continue
        results.append({
            "key": key,
            "old_plan": o.plan,
            "new_plan": n.plan,
            "summary": summarize_plan_diff(o.plan or "", n.plan or ""),
        })
    return results
