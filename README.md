# PGLens — Postgres slow-query reporter

Domain: Data / Database | Stack: Python, psycopg, Jupyter-free CLI

## Progress

- [x] M1: scaffold, connection + credential handling (env/DSN), safe read-only guard
- [ ] M2: pg_stat_statements ingestion + ranking algorithms (mean, total, calls-weighted)
- [ ] M3: EXPLAIN plan capture for top-N queries, text diff between plans
- [ ] M4: rule-based advisor (missing-index heuristics, seq-scan flags, bloat estimate)
- [ ] M5: Markdown + HTML report rendering (tables, collapsible plans)
- [ ] M6: snapshot mode — store baseline, compare next run (regression list)
- [ ] M7: test suite green (mocked connection fixtures + real integration test w/ testcontainers optional)
- [ ] M8: README with sample report, LICENSE, tag v1.0.0

## Project description

CLI that connects to Postgres, pulls pg_stat_statements, ranks queries by mean/total time, and emits annotated reports (plans, bloat hints, index suggestions) as Markdown or HTML.

## Install

```bash
python3 -m venv venv && ./venv/bin/pip install -e .
```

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

## Dev

```bash
./venv/bin/pip install -e . pytest
./venv/bin/pytest -q
```
