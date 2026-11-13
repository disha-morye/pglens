# PGLens — Postgres slow-query reporter

Domain: Data / Database | Stack: Python, psycopg, Jupyter-free CLI

## Progress

- [x] M1: scaffold, connection + credential handling (env/DSN), safe read-only guard
- [x] M2: pg_stat_statements ingestion + ranking algorithms (mean, total, calls-weighted)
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

## Usage

Run the CLI with `pglens` command. For example:

- `pglens doctor` - verify connectivity and read-only mode
- `pglens report --by mean --top 10` - show top 10 queries by mean execution time
- `pglens report --by total --json --top 5` - get JSON output of top 5 queries by total time

See `pglens report --help` for all available options.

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
