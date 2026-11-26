"""Static checks for model-written SQL, applied before anything reaches the database.

This is one of three layers. The others: the server connects as a role whose transactions are
read-only (so a write fails in Postgres even if it slipped past here), and that role only has
SELECT grants on the erp schema. The guard exists to fail fast with a message the model can act on,
and to block things a read-only transaction still allows (pg_sleep, file reads, catalog probing).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

logging.getLogger("sqlglot").setLevel(logging.ERROR)  # unsupported syntax is reported to the model instead

ALLOWED_SCHEMAS = {"erp"}

# Statement/clause types that must never appear anywhere in the tree (including inside CTEs).
_FORBIDDEN_NAMES = [
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Create",
    "Drop",
    "Alter",
    "AlterTable",
    "TruncateTable",
    "Command",
    "Copy",
    "Set",
    "SetItem",
    "Transaction",
    "Commit",
    "Rollback",
    "Grant",
    "Revoke",
    "Into",
    "Lock",
    "Use",
    "Pragma",
    "LoadData",
    "Analyze",
    "Kill",
    "Comment",
    "Refresh",
    "Cache",
    "Uncache",
]
FORBIDDEN_NODES = tuple(getattr(exp, n) for n in _FORBIDDEN_NAMES if hasattr(exp, n))

ALLOWED_ROOTS = tuple(
    getattr(exp, n) for n in ("Select", "Union", "Intersect", "Except", "Subquery") if hasattr(exp, n)
)

DENIED_FUNCTIONS = {
    "pg_sleep",
    "pg_sleep_for",
    "pg_sleep_until",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_reload_conf",
    "pg_rotate_logfile",
    "set_config",
    "current_setting",
    "lo_import",
    "lo_export",
    "lo_get",
    "lo_put",
    "lo_from_bytea",
    "dblink",
    "dblink_exec",
    "dblink_connect",
    "query_to_xml",
    "query_to_xml_and_xmlschema",
    "table_to_xml",
    "cursor_to_xml",
    "database_to_xml",
    "schema_to_xml",
    "txid_current",
    "pg_advisory_lock",
    "pg_try_advisory_lock",
    "pg_notify",
    "nextval",
    "setval",
}
DENIED_FUNCTION_PREFIXES = ("pg_", "lo_", "dblink")


class SQLGuardError(ValueError):
    """The query was rejected before execution. The message is written for the model to read."""


@dataclass(frozen=True)
class GuardedQuery:
    sql: str  # what actually runs: the original query wrapped with a row cap
    original: str
    limit: int


def _function_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.this).lower()
    try:
        return node.sql_name().lower()
    except Exception:  # pragma: no cover - defensive
        return type(node).__name__.lower()


def check_sql(sql: str, limit: int = 100, max_limit: int = 1000) -> GuardedQuery:
    """Validate a model-written query and return a row-capped version, or raise SQLGuardError."""
    if not sql or not sql.strip():
        raise SQLGuardError("Empty query.")
    if limit < 1 or limit > max_limit:
        raise SQLGuardError(f"limit must be between 1 and {max_limit}.")
    cleaned = sql.strip().rstrip(";").strip()

    try:
        statements = [s for s in sqlglot.parse(cleaned, read="postgres") if s is not None]
    except ParseError as e:
        first = str(e).splitlines()[0]
        raise SQLGuardError(f"Could not parse the query as PostgreSQL: {first}") from e
    if len(statements) != 1:
        raise SQLGuardError("Send exactly one SELECT statement (multiple statements are not allowed).")
    tree = statements[0]

    if not isinstance(tree, ALLOWED_ROOTS):
        raise SQLGuardError(f"Only read-only SELECT queries are allowed (got {type(tree).__name__.upper()}).")

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise SQLGuardError(f"Only read-only SELECT queries are allowed (found {type(node).__name__.upper()}).")
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name in DENIED_FUNCTIONS or name.startswith(DENIED_FUNCTION_PREFIXES):
                raise SQLGuardError(f"Function {name}() is not allowed.")
        if isinstance(node, exp.Table):
            if node.catalog:
                raise SQLGuardError("Cross-database references are not allowed.")
            schema = (node.db or "").lower()
            table = (node.name or "").lower()
            if schema and schema not in ALLOWED_SCHEMAS:
                raise SQLGuardError(
                    f"Only tables in the erp schema can be queried (got {schema}.{table}). "
                    "Use list_tables / describe_table to explore the schema."
                )
            if not schema and table.startswith("pg_"):
                raise SQLGuardError("System catalogs are not queryable. Use list_tables / describe_table.")

    wrapped = f"SELECT * FROM (\n{cleaned}\n) AS guarded_query LIMIT {limit + 1}"
    return GuardedQuery(sql=wrapped, original=cleaned, limit=limit)
