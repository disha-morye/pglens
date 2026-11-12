# PGLens — Postgres slow-query reporter

Domain: Data / Database | Stack: Python, psycopg, Jupyter-free CLI

## Progress

- [ ] M1: scaffold, connection + credential handling (env/DSN), safe read-only guard
- [ ] M2: pg_stat_statements ingestion + ranking algorithms (mean, total, calls-weighted)
- [ ] M3: EXPLAIN plan capture for top-N queries, text diff between plans
- [ ] M4: rule-based advisor (missing-index heuristics, seq-scan flags, bloat estimate)
- [ ] M5: Markdown + HTML report rendering (tables, collapsible plans)
- [ ] M6: snapshot mode — store baseline, compare next run (regression list)
- [ ] M7: test suite green (mocked connection fixtures + real integration test w/ testcontainers optional)
- [ ] M8: README with sample report, LICENSE, tag v1.0.0

## Project description

CLI that connects to Postgres, pulls pg_stat_statements, ranks queries by mean/total time, and emits annotated reports (plans, bloat hints, index suggestions) as Markdown or HTML.
