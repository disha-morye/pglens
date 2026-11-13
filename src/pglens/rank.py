"""Ranking algorithms for pg_stat_statements rows.

Three ranking strategies are provided:

1. **total** — sort by cumulative execution time (``total_ms``). Highlights
   queries that consume the most aggregate database time.
2. **mean** — sort by average execution time per call (``mean_ms``).
   Highlights the slowest individual executions regardless of frequency.
3. **calls_weighted** — sort by ``mean_ms * sqrt(calls)``. A balanced metric
   that promotes queries that are both slow and frequent, dampening pure
   one-off spikes. The square-root dampening prevents a single hot but fast
   query from dominating the ranking.

All functions accept an iterable of :class:`pglens.ingest.StatRow` and return
a new list sorted descending by the chosen metric.
"""

from __future__ import annotations

import math
from typing import Iterable, Optional

from pglens.ingest import StatRow


def _calls_weighted_score(row: StatRow) -> float:
    """Score = mean_ms * sqrt(calls) with sqrt(0) = 0."""
    return row.mean_ms * math.sqrt(row.calls)


# ---------------------------------------------------------------------------
# Public ranking functions
# ---------------------------------------------------------------------------

_RANKERS = {
    "total": lambda r: r.total_ms,
    "mean": lambda r: r.mean_ms,
    "calls_weighted": _calls_weighted_score,
}


def rank(rows: Iterable[StatRow], by: str = "total", top: Optional[int] = None) -> list[StatRow]:
    """Return rows sorted by ``by`` metric (descending), optionally capped.

    Args:
        rows: StatRow instances (e.g. from :func:`pglens.ingest.fetch_stats`).
        by: One of ``"total"``, ``"mean"``, ``"calls_weighted"``.
        top: If given, return only the top N rows.

    Raises:
        ValueError: if ``by`` is not a known ranker.
    """
    if by not in _RANKERS:
        raise ValueError(
            f"unknown ranker '{by}'. Available: {', '.join(sorted(_RANKERS))}"
        )

    sorted_rows = sorted(rows, key=_RANKERS[by], reverse=True)
    if top is not None:
        return sorted_rows[:top]
    return sorted_rows


def rank_by_total(rows: Iterable[StatRow], top: Optional[int] = None) -> list[StatRow]:
    """Convenience: rank by cumulative time (total_ms)."""
    return rank(rows, by="total", top=top)


def rank_by_mean(rows: Iterable[StatRow], top: Optional[int] = None) -> list[StatRow]:
    """Convenience: rank by mean time per call (mean_ms)."""
    return rank(rows, by="mean", top=top)


def rank_by_calls_weighted(rows: Iterable[StatRow], top: Optional[int] = None) -> list[StatRow]:
    """Convenience: rank by mean_ms * sqrt(calls)."""
    return rank(rows, by="calls_weighted", top=top)


def available_rankers() -> list[str]:
    """Return the names of all built-in rankers."""
    return sorted(_RANKERS)