"""PGLens — Postgres slow-query reporter.

Connects to Postgres, pulls pg_stat_statements, ranks queries, and emits
annotated reports. All database access is read-only by default.
"""

__version__ = "0.1.0"
