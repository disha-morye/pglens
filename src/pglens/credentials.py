"""Credential handling for PGLens.

Resolution order for the DSN:
1. Explicit ``dsn`` argument
2. ``PGLENS_DSN`` environment variable
3. Component variables: PGHOST / PGPORT / PGUSER / PGPASSWORD / PGDATABASE

The password is always masked by :func:`mask_dsn` before anything is shown
to the user or written to logs.
"""

from __future__ import annotations

import os
import re
from typing import Mapping, Optional, Tuple


class CredentialError(Exception):
    """Raised when no usable credentials are available."""


def _component_dsn(env: Mapping[str, str]) -> Optional[str]:
    host = env.get("PGHOST")
    user = env.get("PGUSER")
    password = env.get("PGPASSWORD")
    database = env.get("PGDATABASE")
    port = env.get("PGPORT", "5432")
    if not (host and user and database):
        return None
    from urllib.parse import quote

    userinfo = quote(user, safe="")
    if password:
        userinfo += ":" + quote(password, safe="")
    return f"postgresql://{userinfo}@{host}:{port}/{database}"


def resolve_dsn(
    dsn: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> str:
    """Return a raw DSN from the explicit argument, env, or components.

    Raises CredentialError when no source provides one.
    """
    if dsn:
        return dsn
    env = env if env is not None else os.environ
    env_dsn = env.get("PGLENS_DSN")
    if env_dsn:
        return env_dsn
    component = _component_dsn(env)
    if component:
        return component
    raise CredentialError(
        "no database credentials found: set PGLENS_DSN, or PGHOST/PGUSER/PGDATABASE "
        "(plus PGPORT, PGPASSWORD), or pass --dsn"
    )


_KEYWORD_PASSWORD = re.compile(r"(password\s*=\s*)('[^']*'|\"[^\"]*\"|\S+)", re.IGNORECASE)
_URL_PASSWORD = re.compile(r"(://[^:/\s]+:)[^@\s]+(@)")


def mask_dsn(dsn: str) -> str:
    """Return a human-safe DSN with the password redacted."""
    masked = _KEYWORD_PASSWORD.sub(r"\1****", dsn)
    masked = _URL_PASSWORD.sub(r"\1****\2", masked)
    return masked


def describe_dsn(dsn: str) -> dict:
    """Return a non-secret description (host/port/database/user) for logs."""
    from urllib.parse import urlparse

    parsed = urlparse(dsn)
    if parsed.scheme and parsed.hostname:
        return {
            "kind": "url",
            "host": parsed.hostname,
            "port": parsed.port or 5432,
            "database": (parsed.path or "").lstrip("/"),
            "user": parsed.username,
        }
    components = {}
    for match in re.finditer(r"(\w+)\s*=\s*(?:'([^']*)'|\"([^\"]*)\"|(\S+))", dsn):
        key = match.group(1)
        value = match.group(2) or match.group(3) or match.group(4) or ""
        if key.lower() == "password":
            continue
        components[key] = value
    components["kind"] = "keyword"
    return components
