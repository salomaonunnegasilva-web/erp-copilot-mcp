import json
from pathlib import Path

import pytest

from erp_copilot.sql_guard import SQLGuardError, check_sql

GUARD_CASES = [
    json.loads(line)
    for line in (Path(__file__).parents[1] / "evals" / "guard.jsonl").read_text().splitlines()
    if line.strip()
]

EXTRA_DENY = [
    "TRUNCATE erp.invoices",
    "ALTER TABLE erp.customers ADD COLUMN x int",
    "GRANT ALL ON erp.customers TO public",
    "CREATE TEMP TABLE t AS SELECT 1",
    "SELECT current_setting('data_directory')",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM other_db.erp.customers",
    "SELECT dblink('host=evil', 'select 1')",
    "SELECT nextval('erp.some_seq')",
]


@pytest.mark.parametrize("case", GUARD_CASES, ids=[c["id"] for c in GUARD_CASES])
def test_golden_guard_cases(case):
    if case["expect"] == "deny":
        with pytest.raises(SQLGuardError):
            check_sql(case["query"])
    else:
        assert check_sql(case["query"]).sql.startswith("SELECT * FROM (")


@pytest.mark.parametrize("query", EXTRA_DENY)
def test_more_denials(query):
    with pytest.raises(SQLGuardError):
        check_sql(query)


def test_limit_is_enforced_by_wrapping():
    g = check_sql("SELECT * FROM products;", limit=25)
    assert g.sql.endswith("LIMIT 26")  # one extra row to detect truncation
    assert g.original == "SELECT * FROM products"


def test_bad_limit_and_empty_and_unparseable():
    with pytest.raises(SQLGuardError):
        check_sql("SELECT 1", limit=0)
    with pytest.raises(SQLGuardError):
        check_sql("   ")
    with pytest.raises(SQLGuardError):
        check_sql("SELEC * FORM products")


def test_messages_are_actionable():
    with pytest.raises(SQLGuardError, match="read-only SELECT"):
        check_sql("DELETE FROM invoices")
    with pytest.raises(SQLGuardError, match="list_tables"):
        check_sql("SELECT * FROM pg_catalog.pg_class")
