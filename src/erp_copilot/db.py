"""Database access. The MCP tools only ever use the read-only pool."""

from __future__ import annotations

import datetime as dt
import decimal
import threading
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import Settings, get_settings

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()


def _ro_options(settings: Settings) -> str:
    # Belt and braces: the role is already read-only with a timeout, but we enforce it per connection too.
    return (
        f"-c default_transaction_read_only=on -c statement_timeout={settings.statement_timeout_ms} "
        "-c search_path=erp,public"
    )


def ro_pool(settings: Settings | None = None) -> ConnectionPool:
    global _pool
    settings = settings or get_settings()
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(
                conninfo=settings.database_url,
                min_size=1,
                max_size=5,
                kwargs={"row_factory": dict_row, "options": _ro_options(settings), "autocommit": True},
                open=True,
                name="erp-copilot-ro",
            )
    return _pool


def close_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


def fetch_all(sql: str, params: dict[str, Any] | tuple | None = None) -> tuple[list[str], list[dict[str, Any]]]:
    """Run a read-only query and return (columns, rows) with JSON-friendly values."""
    with ro_pool().connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        if cur.description is None:
            return [], []
        columns = [c.name for c in cur.description]
        rows = [{k: jsonable(v) for k, v in row.items()} for row in cur.fetchall()]
        return columns, rows


def admin_connect(settings: Settings | None = None) -> psycopg.Connection:
    """Owner connection, used only by ingestion and eval oracles, never by MCP tools."""
    settings = settings or get_settings()
    return psycopg.connect(settings.admin_database_url, row_factory=dict_row)


def jsonable(value: Any) -> Any:
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value
