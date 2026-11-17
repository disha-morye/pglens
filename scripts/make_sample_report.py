"""Regenerate the sample PGLens report committed under examples/.

The Docker daemon was unavailable when the sample was produced, so the
report is built from a synthetic pg_stat_statements snapshot modelling a
realistic e-commerce workload (orders, order_items, sessions, events).
The queries, row counts and plans are hand-written to be representative;
everything is fed through the *real* ingest/rank/advisor/render pipeline,
so the output format is exactly what `pglens render` produces against a
live database.

Run: ./venv/bin/python scripts/make_sample_report.py
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pglens.advisor import generate_advice
from pglens.explain import PlanCapture
from pglens.ingest import StatRow, summarize
from pglens.rank import rank
from pglens.render import build_report_context, render

ROWS = [
    StatRow(
        queryid="-8213450987123456789",
        query="SELECT o.id, o.status, sum(oi.quantity * oi.unit_price) AS total "
        "FROM orders o JOIN order_items oi ON oi.order_id = o.id "
        "WHERE o.created_at > now() - interval '30 days' AND o.status = 'pending' "
        "GROUP BY o.id, o.status ORDER BY total DESC LIMIT 50",
        calls=18432, total_ms=2_912_440.0, mean_ms=158.0, min_ms=41.0, max_ms=2411.0,
        rows=921_600, shared_blks_hit=18_400_000, shared_blks_sent=612_000,
        shared_blks_dirtied=0, shared_blks_readable=612_000,
        local_blks_hit=0, local_blks_sent=0, local_blks_dirtied=0, local_blks_readable=0,
        blk_read_ms=48_900.0, blk_write_ms=0.0,
    ),
    StatRow(
        queryid="3301928475612093847",
        query="SELECT u.email, count(s.id) AS sessions FROM users u "
        "LEFT JOIN sessions s ON s.user_id = u.id AND s.started_at > now() - interval '7 days' "
        "WHERE u.last_seen_at > now() - interval '30 days' GROUP BY u.email",
        calls=9204, total_ms=1_734_120.0, mean_ms=188.4, min_ms=90.0, max_ms=1980.0,
        rows=410_220, shared_blks_hit=9_800_000, shared_blks_sent=388_000,
        shared_blks_dirtied=0, shared_blks_readable=388_000,
        local_blks_hit=0, local_blks_sent=0, local_blks_dirtied=0, local_blks_readable=0,
        blk_read_ms=31_200.0, blk_write_ms=0.0,
    ),
    StatRow(
        queryid="-1102938475612938475",
        query="UPDATE inventory SET stock = stock - $1 WHERE sku = $2 AND stock >= $1",
        calls=41230, total_ms=822_340.0, mean_ms=19.9, min_ms=2.0, max_ms=640.0,
        rows=41_230, shared_blks_hit=6_200_000, shared_blks_sent=8_400,
        shared_blks_dirtied=41_000, shared_blks_readable=8_400,
        local_blks_hit=0, local_blks_sent=0, local_blks_dirtied=0, local_blks_readable=0,
        blk_read_ms=640.0, blk_write_ms=5_120.0,
    ),
    StatRow(
        queryid="7766554433221122110",
        query="SELECT date_trunc('hour', e.ts) AS hour, e.type, count(*) "
        "FROM events e WHERE e.tenant_id = $1 AND e.ts > now() - interval '24 hours' "
        "GROUP BY hour, e.type ORDER BY hour",
        calls=6100, total_ms=512_700.0, mean_ms=84.0, min_ms=30.0, max_ms=980.0,
        rows=146_400, shared_blks_hit=3_100_000, shared_blks_sent=245_000,
        shared_blks_dirtied=0, shared_blks_readable=245_000,
        local_blks_hit=0, local_blks_sent=0, local_blks_dirtied=0, local_blks_readable=0,
        blk_read_ms=19_800.0, blk_write_ms=0.0,
    ),
    StatRow(
        queryid="-9988776655443322110",
        query="SELECT count(*) FROM orders WHERE status = 'pending'",
        calls=25901, total_ms=310_900.0, mean_ms=12.0, min_ms=1.0, max_ms=210.0,
        rows=25_901, shared_blks_hit=2_590_100, shared_blks_sent=129_505,
        shared_blks_dirtied=0, shared_blks_readable=129_505,
        local_blks_hit=0, local_blks_sent=0, local_blks_dirtied=0, local_blks_readable=0,
        blk_read_ms=10_360.0, blk_write_ms=0.0,
    ),
    StatRow(
        queryid="1234567890123456789",
        query="SELECT id, total_cents, created_at FROM orders "
        "WHERE id = $1",
        calls=88002, total_ms=264_006.0, mean_ms=3.0, min_ms=0.5, max_ms=25.0,
        rows=88_002, shared_blks_hit=1_760_000, shared_blks_sent=0,
        shared_blks_dirtied=0, shared_blks_readable=0,
        local_blks_hit=0, local_blks_sent=0, local_blks_dirtied=0, local_blks_readable=0,
        blk_read_ms=0.0, blk_write_ms=0.0,
    ),
]

PLANS = [
    PlanCapture(
        queryid="-8213450987123456789",
        query=ROWS[0].query,
        plan="""Limit  (cost=28411.55..28411.68 rows=50 width=40)
  ->  Sort  (cost=28411.55..28506.12 rows=37828 width=40)
        Sort Key: (sum((oi.quantity * oi.unit_price))) DESC
        ->  HashAggregate  (cost=26120.31..27239.44 rows=37828 width=40)
              ->  Hash Join  (cost=4120.00..24980.11 rows=228880 width=24)
                    Hash Cond: (oi.order_id = o.id)
                    ->  Seq Scan on order_items oi  (cost=0.00..14120.00 rows=612000 width=16)
                    ->  Hash  (cost=3800.00..3800.00 rows=25600 width=16)
                          ->  Seq Scan on orders o  (cost=0.00..3800.00 rows=25600 width=16)
                                Filter: ((created_at > (now() - '30 days'::interval)) AND (status = 'pending'::text))""",
    ),
    PlanCapture(
        queryid="3301928475612093847",
        query=ROWS[1].query,
        plan="""HashAggregate  (cost=22110.40..23480.10 rows=54880 width=36)
  ->  Hash Right Join  (cost=810.00..19880.00 rows=444032 width=28)
        Hash Cond: (s.user_id = u.id)
        ->  Seq Scan on sessions s  (cost=0.00..15200.00 rows=380000 width=12)
              Filter: (started_at > (now() - '7 days'::interval))
        ->  Hash  (cost=700.00..700.00 rows=8800 width=24)
              ->  Seq Scan on users u  (cost=0.00..700.00 rows=8800 width=24)
                    Filter: (last_seen_at > (now() - '30 days'::interval))""",
    ),
    PlanCapture(
        queryid="7766554433221122110",
        query=ROWS[3].query,
        plan="""Sort  (cost=3120.40..3120.90 rows=200 width=32)
  ->  GroupAggregate  (cost=2980.00..3112.00 rows=200 width=32)
        ->  Index Scan using events_tenant_ts_idx on events e  (cost=0.44..2600.00 rows=38500 width=24)
              Index Cond: ((tenant_id = $1) AND (ts > (now() - '24 hours'::interval)))""",
    ),
    PlanCapture(
        queryid="-9988776655443322110",
        query=ROWS[4].query,
        plan="""Aggregate  (cost=3412.00..3412.01 rows=1 width=8)
  ->  Seq Scan on orders  (cost=0.00..3288.00 rows=49600 width=0)
        Filter: (status = 'pending'::text)""",
    ),
]


def main() -> None:
    root = os.path.join(os.path.dirname(__file__), "..")
    summary = summarize(ROWS)
    ranked = rank(ROWS, by="total", top=10)
    advice = generate_advice(ROWS, PLANS)
    ctx = build_report_context(
        summary, ranked, advice, PLANS, by="total",
        generated_at="2026-11-17 12:00 UTC",
    )

    md = render(ctx, "markdown")
    html_out = render(ctx, "html")

    with open(os.path.join(root, "examples", "sample_report.md"), "w") as fh:
        fh.write(md)
    with open(os.path.join(root, "examples", "sample_report.html"), "w") as fh:
        fh.write(html_out)

    counts = {
        "queries": len(ROWS),
        "advice": len(advice),
        "md_bytes": len(md),
        "html_bytes": len(html_out),
    }
    print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()
