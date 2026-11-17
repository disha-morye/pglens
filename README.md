# PGLens — Postgres slow-query reporter

Domain: Data / Database | Stack: Python, psycopg, Jupyter-free CLI

## Progress

- [x] M1: scaffold, connection + credential handling (env/DSN), safe read-only guard
- [x] M2: pg_stat_statements ingestion + ranking algorithms (mean, total, calls-weighted)
- [x] M3: EXPLAIN plan capture for top-N queries, text diff between plans
- [x] M4: rule-based advisor (missing-index heuristics, seq-scan flags, bloat estimate) — generated via `pglens advise`
- [x] M5: Markdown + HTML report rendering (tables, collapsible plans) — `pglens render --format markdown|html`
- [x] M6: snapshot mode — store baseline, compare next run (regression list) — `pglens snapshot` / `pglens compare` / `pglens regress`
- [x] M7: test suite green (mocked connection fixtures + real integration test w/ testcontainers optional) — `./venv/bin/pytest -q` (106 passed, 1 skipped w/o Docker)
- [x] M8: README with sample report, LICENSE, tag v1.0.0 — [`examples/sample_report.md`](examples/sample_report.md) / [`examples/sample_report.html`](examples/sample_report.html) (regenerate via `scripts/make_sample_report.py`)

## Project description

CLI that connects to Postgres, pulls pg_stat_statements, ranks queries by mean/total time, and emits annotated reports (plans, bloat hints, index suggestions) as Markdown or HTML.

## Install

```bash
python3 -m venv venv && ./venv/bin/pip install -e .
```

## Usage

Run the CLI with `pglens` command. For example:

- `pglens doctor` - verify connectivity and read-only mode
- `pglens report --by mean --top 10` - show top 10 queries by mean execution time
- `pglens report --by total --json --top 5` - get JSON output of top 5 queries by total time
- `pglens explain --by mean --top 5 --output plans.json` - capture read-only EXPLAIN plans for the top 5 queries (JSON file)
- `pglens plans-diff old.json new.json` - diff two plan captures (cost/rows drift, unmatched queries)

See `pglens report --help` and `pglens explain --help` for all available options.

## Usage (M3) — EXPLAIN plans

```bash
pglens explain --by total --top 10 --output plans.json   # capture plans, write JSON
pglens plans-diff plans.json plans_v2.json               # diff two captures
```

Plans are captured with plain `EXPLAIN (FORMAT TEXT)` only — never
`EXPLAIN ANALYZE` (which *executes* the statement). Server-side parameter
placeholders (`$1`, `$2` ...) are substituted with `NULL` *outside* string
literals so the planner can produce a plan.

## Usage (M5) — Report rendering

```bash
pglens render --by total --top 10 > report.md        # Markdown report to stdout
pglens render --format html --output report.html     # self-contained HTML page
pglens render --plans plans.json --format html       # reuse a saved plan capture
```

The report combines a summary header (queries tracked, calls, total time,
rows, disk block reads), a ranked top-N query table, advisor recommendations
grouped by severity, and EXPLAIN plans — collapsible `<details>` blocks in
HTML, fenced code blocks in Markdown. The HTML output is self-contained
(inline CSS, no external assets) and escapes all dynamic content.

## Usage (M4) — Advisor

```bash
pglens advise --by total --top 10                        # analyze top-10 by total time, capture plans live
pglens advise --by mean --top 5 --plans plans.json       # use pre-captured plans file
pglens advise --json                                     # machine-readable output
```

Three advisor rules run on each query:

1. **missing_index** — slow, frequently-called queries (default: ≥1 s total, ≥10 calls) are flagged; severity rises when the plan shows a Seq Scan or the WHERE clause has multiple equality predicates.
2. **seq_scan** — EXPLAIN plans containing `Seq Scan on <table>` are flagged; severity drops to low when an index scan is also present (hybrid plan).
3. **bloat** — tables whose disk block reads exceed the expected page count by >5× are flagged for VACUUM/ANALYZE.

## Usage (M6) — Snapshot / regression

```bash
pglens snapshot --output baseline.json          # capture current state as baseline
pglens compare baseline.json                    # compare latest run vs baseline
pglens compare baseline.json --threshold 15     # tighter threshold (15%)
pglens regress baseline.json                    # CI gate: exit 1 if regressions found
```

Snapshots fingerprint each query by `queryid` (pg_stat_statements' stable
identity), falling back to the literal-stripped query text. The compare step
classifies each query as:

- **regression** — per-call mean_ms or total_ms increased beyond the
  threshold (default 20%).
- **improvement** — decreased beyond the threshold.
- **new** / **gone** — added or removed since the baseline.

`pglens regress` is a CI gate: it exits 1 when any regressions exist.

## Usage (M1)

```bash
export PGLENS_DSN=postgresql://user:pass@host:5432/dbname
# or component vars: PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE

pglens doctor         # resolve DSN (password masked), connect read-only, SELECT version()
```

All `fetch_all` calls go through a statement guard (SELECT/WITH/EXPLAIN/SHOW
only, comments and string literals stripped before classification) and the
connection is opened with `default_transaction_read_only=on` plus a
`statement_timeout`.

## Sample report

A fully rendered example lives in [`examples/sample_report.md`](examples/sample_report.md)
(and a self-contained HTML version in [`examples/sample_report.html`](examples/sample_report.html)).
It was produced by feeding a synthetic `pg_stat_statements` snapshot of an
e-commerce workload (orders, order_items, sessions, events) through the real
`ingest → rank → advisor → render` pipeline — the Docker daemon was
unavailable when the sample was cut, so the inputs are synthetic but the
output format is exactly what `pglens render` emits against a live database.
Regenerate it any time with:

```bash
./venv/bin/python scripts/make_sample_report.py
```

## Dev

```bash
./venv/bin/pip install -e . pytest
./venv/bin/pytest -q
```
