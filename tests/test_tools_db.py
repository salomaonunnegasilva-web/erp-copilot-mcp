"""Integration tests against the sample database (skipped when it is not available)."""

import asyncio
import json
import os
import sys

import pytest

from erp_copilot import erp_tools
from erp_copilot.config import Settings
from erp_copilot.db import fetch_all
from erp_copilot.ingest import ingest
from erp_copilot.search import search_documents
from erp_copilot.server import create_server

pytestmark = pytest.mark.db


def call(name, args):
    result = asyncio.run(create_server(Settings()).call_tool(name, args))
    assert not result.is_error
    return result.structured_content


def test_connection_is_read_only():
    _, rows = fetch_all("SELECT current_setting('default_transaction_read_only') AS ro")
    assert rows[0]["ro"] == "on"
    with pytest.raises(Exception, match="read-only"):
        fetch_all("CREATE TEMP TABLE nope (x int)")


def test_guard_and_database_both_block_writes():
    assert erp_tools.run_readonly_query("UPDATE erp.customers SET on_credit_hold = false")["denied"] is True


def test_query_errors_come_back_as_messages():
    result = erp_tools.run_readonly_query("SELECT no_such_column FROM products")
    assert result["denied"] is False and "UndefinedColumn" in result["error"]


def test_low_stock_rule_and_discontinued_exclusion():
    data = erp_tools.get_low_stock()
    assert data["total_low_stock"] > 0
    for item in data["items"]:
        assert item["qty_available"] <= item["reorder_point"]
    _, disc = fetch_all("SELECT sku FROM erp.products WHERE discontinued")
    assert not {d["sku"] for d in disc} & {i["sku"] for i in data["items"]}


def test_open_orders_overdue_filter():
    data = erp_tools.get_open_orders(overdue_only=True)
    assert data["orders"] and all(o["is_late"] and o["days_late"] > 0 for o in data["orders"])


def test_credit_hold_customer_summary():
    data = erp_tools.get_customer_summary("Gulf Coast Fabrication")
    assert data["profile"]["on_credit_hold"] is True
    assert data["invoices"]["oldest_overdue_days"] > 30
    assert any("credit hold" in f.lower() for f in data["flags"])


def test_ambiguous_and_unknown_customers():
    assert "matches" in erp_tools.get_customer_summary("Mining")
    assert "error" in erp_tools.get_customer_summary("No Such Company")


def test_describe_table_rejects_unknown_tables():
    assert "error" in erp_tools.describe_table("pg_authid")
    assert erp_tools.describe_table("erp.products")["primary_key"] == ["product_id"]


def test_search_returns_page_citations():
    results = search_documents("What is the restocking fee?", top_k=3)
    assert results[0]["citation"] == "[Returns & RMA Policy, p. 2]"
    assert "15%" in results[0]["text"]


def test_tool_calls_are_audited(audit_log):
    call("get_low_stock", {"warehouse": "SAO"})
    call("run_readonly_query", {"query": "DROP TABLE erp.customers"})
    events = [json.loads(line) for line in audit_log.read_text().splitlines()]
    assert [e["tool"] for e in events] == ["get_low_stock", "run_readonly_query"]
    assert events[0]["status"] == "ok" and events[0]["rows"] == len(
        call("get_low_stock", {"warehouse": "SAO"})["items"]
    )
    assert events[1]["status"] == "denied" and "read-only" in events[1]["reason"]
    assert all(e["duration_ms"] >= 0 and e["event_id"] for e in events)


def test_reingest_is_idempotent():
    _, before = fetch_all("SELECT count(*) AS n FROM docs.chunks")
    stats = ingest()
    _, after = fetch_all("SELECT count(*) AS n FROM docs.chunks")
    assert before[0]["n"] == after[0]["n"] == stats["chunks"]


def test_stdio_server_end_to_end():
    """Spawn the real stdio server (what Claude Desktop does) and call tools through an MCP client."""
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def scenario():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "erp_copilot.cli", "serve", "--transport", "stdio"], env={**os.environ}
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            low = await session.call_tool("get_low_stock", {})
            denied = await session.call_tool("run_readonly_query", {"query": "DELETE FROM invoices"})
            return names, low.structured_content, denied.structured_content

    names, low, denied = asyncio.run(scenario())
    assert "search_documents" in names
    assert low["total_low_stock"] > 0
    assert denied["denied"] is True
