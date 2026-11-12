"""PGLens CLI entry point."""

from __future__ import annotations

import click

from pglens import __version__
from pglens.connection import connect, fetch_all
from pglens.credentials import CredentialError, describe_dsn, mask_dsn, resolve_dsn


@click.group(help="PGLens — Postgres slow-query reporter (read-only).")
@click.version_option(__version__, prog_name="pglens")
def main() -> None:
    pass


@main.command(help="Verify connectivity and read-only mode.")
@click.option("--dsn", default=None, help="Connection DSN (defaults to PGLENS_DSN / PG* env vars).")
def doctor(dsn: str | None) -> None:
    try:
        resolved = resolve_dsn(dsn)
    except CredentialError as exc:
        click.echo(f"[FAIL] {exc}")
        raise SystemExit(2)

    info = describe_dsn(resolved)
    target = info.get("host", "?") if isinstance(info, dict) else "?"
    db = info.get("database", "?") if isinstance(info, dict) else "?"
    click.echo(f"DSN   : {mask_dsn(resolved)}")
    click.echo(f"Target: host={target} database={db}")

    conn = None
    try:
        conn = connect(resolved)
        rows = fetch_all(conn, "SELECT version()")
        version = rows[0].get("version") if rows else "?"
        click.echo(f"Status: connected (read-only) — {version}")
    except Exception as exc:  # noqa: BLE001 - doctor should report, not traceback
        click.echo(f"[FAIL] could not connect: {exc}")
        raise SystemExit(1)
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    main()
