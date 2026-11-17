# PGLens Slow-Query Report

_Generated 2026-11-17 12:00 UTC · ranked by `total`_

## Summary

- Queries tracked: **6**
- Total calls: **188869**
- Total time: **6556.51s**
- Total rows: **1633353**
- Total disk block reads: **1382905**

## Top queries

| # | calls | total_ms | mean_ms | rows | iops | cache_hit | query |
|---|-------|----------|---------|------|------|-----------|-------|
| 1 | 18432 | 2912440.0 | 158.00 | 921600 | 612000 | 96.8% | SELECT o.id, o.status, sum(oi.quantity * oi.unit_price) AS total FROM orders o JOIN order_items oi ON oi.order_id = o.i… |
| 2 | 9204 | 1734120.0 | 188.40 | 410220 | 388000 | 96.2% | SELECT u.email, count(s.id) AS sessions FROM users u LEFT JOIN sessions s ON s.user_id = u.id AND s.started_at > now() … |
| 3 | 41230 | 822340.0 | 19.90 | 41230 | 8400 | 99.9% | UPDATE inventory SET stock = stock - $1 WHERE sku = $2 AND stock >= $1 |
| 4 | 6100 | 512700.0 | 84.00 | 146400 | 245000 | 92.7% | SELECT date_trunc('hour', e.ts) AS hour, e.type, count(*) FROM events e WHERE e.tenant_id = $1 AND e.ts > now() - inter… |
| 5 | 25901 | 310900.0 | 12.00 | 25901 | 129505 | 95.2% | SELECT count(*) FROM orders WHERE status = 'pending' |
| 6 | 88002 | 264006.0 | 3.00 | 88002 | 0 | 100.0% | SELECT id, total_cents, created_at FROM orders WHERE id = $1 |

## Advisor recommendations

_5 high · 6 medium · 3 low_

| severity | kind | target | message |
|----------|------|--------|---------|
| high | bloat | orders | Table 'orders' shows 612000 blocks read vs 9217 expected (ratio 66.4x) — possible bloat, consider VACUUM/ANALYZE |
| high | bloat | order_items | Table 'order_items' shows 612000 blocks read vs 9217 expected (ratio 66.4x) — possible bloat, consider VACUUM/ANALYZE |
| high | bloat | users | Table 'users' shows 388000 blocks read vs 4103 expected (ratio 94.6x) — possible bloat, consider VACUUM/ANALYZE |
| high | bloat | sessions | Table 'sessions' shows 388000 blocks read vs 4103 expected (ratio 94.6x) — possible bloat, consider VACUUM/ANALYZE |
| high | bloat | events | Table 'events' shows 245000 blocks read vs 1465 expected (ratio 167.2x) — possible bloat, consider VACUUM/ANALYZE |
| medium | missing_index | -8213450987123456789 | missing_index: Query called 18432x with 2912440ms total time — consider adding an index on filtered columns |
| medium | missing_index | 3301928475612093847 | missing_index: Query called 9204x with 1734120ms total time — consider adding an index on filtered columns |
| medium | missing_index | -9988776655443322110 | missing_index: Query called 25901x with 310900ms total time — consider adding an index on filtered columns |
| medium | seq_scan | -8213450987123456789 | Sequential scan on table 'order_items' — consider an index |
| medium | seq_scan | 3301928475612093847 | Sequential scan on table 'sessions' — consider an index |
| medium | seq_scan | -9988776655443322110 | Sequential scan on table 'orders' — consider an index |
| low | missing_index | -1102938475612938475 | missing_index: Query called 41230x with 822340ms total time — consider adding an index on filtered columns |
| low | missing_index | 7766554433221122110 | missing_index: Query called 6100x with 512700ms total time — consider adding an index on filtered columns |
| low | missing_index | 1234567890123456789 | missing_index: Query called 88002x with 264006ms total time — consider adding an index on filtered columns |

## EXPLAIN plans

<details> and raw text — plain EXPLAIN only, never ANALYZE.

### Query 1 — `-8213450987123456789`

```
Limit  (cost=28411.55..28411.68 rows=50 width=40)
  ->  Sort  (cost=28411.55..28506.12 rows=37828 width=40)
        Sort Key: (sum((oi.quantity * oi.unit_price))) DESC
        ->  HashAggregate  (cost=26120.31..27239.44 rows=37828 width=40)
              ->  Hash Join  (cost=4120.00..24980.11 rows=228880 width=24)
                    Hash Cond: (oi.order_id = o.id)
                    ->  Seq Scan on order_items oi  (cost=0.00..14120.00 rows=612000 width=16)
                    ->  Hash  (cost=3800.00..3800.00 rows=25600 width=16)
                          ->  Seq Scan on orders o  (cost=0.00..3800.00 rows=25600 width=16)
                                Filter: ((created_at > (now() - '30 days'::interval)) AND (status = 'pending'::text))
```

### Query 2 — `3301928475612093847`

```
HashAggregate  (cost=22110.40..23480.10 rows=54880 width=36)
  ->  Hash Right Join  (cost=810.00..19880.00 rows=444032 width=28)
        Hash Cond: (s.user_id = u.id)
        ->  Seq Scan on sessions s  (cost=0.00..15200.00 rows=380000 width=12)
              Filter: (started_at > (now() - '7 days'::interval))
        ->  Hash  (cost=700.00..700.00 rows=8800 width=24)
              ->  Seq Scan on users u  (cost=0.00..700.00 rows=8800 width=24)
                    Filter: (last_seen_at > (now() - '30 days'::interval))
```

### Query 4 — `7766554433221122110`

```
Sort  (cost=3120.40..3120.90 rows=200 width=32)
  ->  GroupAggregate  (cost=2980.00..3112.00 rows=200 width=32)
        ->  Index Scan using events_tenant_ts_idx on events e  (cost=0.44..2600.00 rows=38500 width=24)
              Index Cond: ((tenant_id = $1) AND (ts > (now() - '24 hours'::interval)))
```

### Query 5 — `-9988776655443322110`

```
Aggregate  (cost=3412.00..3412.01 rows=1 width=8)
  ->  Seq Scan on orders  (cost=0.00..3288.00 rows=49600 width=0)
        Filter: (status = 'pending'::text)
```
