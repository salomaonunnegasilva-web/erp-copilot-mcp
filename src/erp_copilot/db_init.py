"""Idempotent database setup for shared environments (staging, production).

Locally, docker compose loads db/init/*.sql on the database's first start. A managed Postgres (Neon,
Supabase, RDS, Cloud SQL...) has no such hook, so the CD pipeline runs `erp-copilot init-db` instead:

1. extension + read-only role (00_*.sql), with the role's password taken from READONLY_PASSWORD
   instead of the dev default;
2. schema and sample data (01_*, 02_*), only if the erp schema has not been created yet;
3. the role's password is (re)set on every run, so rotating the secret is just a redeploy.

It connects with ADMIN_DATABASE_URL. The MCP server itself never needs those credentials.
"""

from __future__ import annotations

import os
from pathlib import Path

from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from .config import Settings, get_settings

DEV_PASSWORD = "copilot_ro"
LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1", "db"}
MIN_PASSWORD_LENGTH = 16


def _is_local(url: str) -> bool:
    host = conninfo_to_dict(url).get("host") or ""
    return host in LOCAL_HOSTS or host.startswith("/")


def resolve_readonly_password(admin_url: str, password: str | None) -> str:
    """Use READONLY_PASSWORD when given. The dev default is only accepted for a database on this machine."""
    if password:
        if len(password) < MIN_PASSWORD_LENGTH and not _is_local(admin_url):
            raise SystemExit(f"READONLY_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters.")
        return password
    if _is_local(admin_url):
        return DEV_PASSWORD
    raise SystemExit(
        "READONLY_PASSWORD is required for a remote database. Generate one, e.g. "
        'python -c "import secrets; print(secrets.token_urlsafe(32))"'
    )


def init_db(settings: Settings | None = None, sql_dir: str | Path = "db/init", password: str | None = None) -> dict:
    import psycopg

    settings = settings or get_settings()
    password = resolve_readonly_password(settings.admin_database_url, password or os.environ.get("READONLY_PASSWORD"))
    files = sorted(Path(sql_dir).glob("*.sql"))
    if not files:
        raise SystemExit(f"No .sql files found in {sql_dir}")
    role = settings.readonly_role

    set_password = sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(password))
    applied: list[str] = []
    with psycopg.connect(settings.admin_database_url, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT to_regclass('erp.company_settings') IS NOT NULL")
        already_loaded = cur.fetchone()[0]
        for path in files:
            is_role_script = path.name.startswith("00_")
            if already_loaded and not is_role_script:
                continue
            text = path.read_text(encoding="utf-8")
            if is_role_script:
                # Never create the role with the dev password outside this machine, even for a moment.
                literal = sql.Literal(password).as_string(conn)
                text = text.replace(f"PASSWORD '{DEV_PASSWORD}'", f"PASSWORD {literal}")
            cur.execute(text)
            applied.append(path.name)
        cur.execute(set_password)

    return {"applied": applied, "schema_already_loaded": already_loaded, "readonly_role": role}
