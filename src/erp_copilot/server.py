"""MCP server: read-only ERP tools + document search with citations."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__, erp_tools
from .audit import audited
from .auth import build_auth
from .config import Settings, get_settings
from .search import search_documents as _search_documents

INSTRUCTIONS = """\
You are connected, read-only, to the ERP of Serra Industrial Supply (an industrial distributor with
warehouses BHZ, SAO and HOU) and to its library of SOPs and policies.

- Prefer the business tools (get_open_orders, get_low_stock, get_customer_summary) over raw SQL.
- Before writing SQL, call list_tables and describe_table. Only single SELECT statements on the erp
  schema are allowed; use erp.today() instead of CURRENT_DATE.
- For any question about policy, process or "what should we do", call search_documents and cite
  every claim as [Document, p. N] using the citation field.
- Every number in an answer must come from a tool result. Say so when the data does not answer the question.
- You cannot change data. If asked to, explain that this connection is read-only.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def create_server(settings: Settings | None = None) -> MCPServer:
    settings = settings or get_settings()
    verifier, auth = build_auth(settings)
    mcp = MCPServer(
        name="erp-copilot",
        title="ERP Copilot",
        description="Read-only ERP data and SOP search with citations",
        instructions=INSTRUCTIONS,
        version=__version__,
        token_verifier=verifier,
        auth=auth,
    )

    @mcp.tool(title="List ERP tables", annotations=READ_ONLY)
    @audited()
    def list_tables() -> dict[str, Any]:
        """List the tables and views in the ERP schema with descriptions and approximate row counts."""
        return erp_tools.list_tables()

    @mcp.tool(title="Describe an ERP table", annotations=READ_ONLY)
    @audited()
    def describe_table(
        table: Annotated[str, Field(description="Table or view name in the erp schema, e.g. 'invoices'.")],
    ) -> dict[str, Any]:
        """Columns (with types and descriptions), primary key, foreign keys and 3 sample rows for one table."""
        return erp_tools.describe_table(table)

    @mcp.tool(title="Run a read-only SQL query", annotations=READ_ONLY)
    @audited()
    def run_readonly_query(
        query: Annotated[str, Field(description="One PostgreSQL SELECT statement over the erp schema.")],
        limit: Annotated[int, Field(ge=1, le=1000, description="Maximum rows to return.")] = 100,
    ) -> dict[str, Any]:
        """Run one SELECT on the erp schema. Writes, DDL, multiple statements, system catalogs and unsafe
        functions are rejected before execution; the connection itself is read-only with a 5 s timeout.
        Returns columns, rows, row_count and whether the result was truncated."""
        return erp_tools.run_readonly_query(query, limit)

    @mcp.tool(title="Open sales orders", annotations=READ_ONLY)
    @audited()
    def get_open_orders(
        customer: Annotated[str | None, Field(description="Customer name (partial match) or id.")] = None,
        warehouse: Annotated[str | None, Field(description="Warehouse code: BHZ, SAO or HOU.")] = None,
        overdue_only: Annotated[bool, Field(description="Only orders past their required date.")] = False,
        limit: Annotated[int, Field(ge=1, le=500)] = 50,
    ) -> dict[str, Any]:
        """Open sales orders (status open or picking) with value, credit-hold flag and days late."""
        return erp_tools.get_open_orders(customer, warehouse, overdue_only, limit)

    @mcp.tool(title="Low-stock items", annotations=READ_ONLY)
    @audited()
    def get_low_stock(
        warehouse: Annotated[str | None, Field(description="Warehouse code: BHZ, SAO or HOU.")] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 100,
    ) -> dict[str, Any]:
        """Items whose available quantity (on hand - reserved) is at or below the reorder point, with open
        PO quantity, supplier and lead time. needs_po = true means no open PO covers it yet."""
        return erp_tools.get_low_stock(warehouse, limit)

    @mcp.tool(title="Customer account summary", annotations=READ_ONLY)
    @audited()
    def get_customer_summary(
        customer: Annotated[str, Field(description="Customer name (partial match) or id.")],
    ) -> dict[str, Any]:
        """Credit status, open orders, open and overdue invoices, credit exposure and risk flags for a customer."""
        return erp_tools.get_customer_summary(customer)

    @mcp.tool(title="Search SOPs and policies", annotations=READ_ONLY)
    @audited()
    def search_documents(
        query: Annotated[str, Field(description="Natural-language question or keywords.")],
        top_k: Annotated[int, Field(ge=1, le=10)] = 5,
    ) -> dict[str, Any]:
        """Hybrid (semantic + keyword) search over the company's SOP and policy PDFs. Each result has the
        passage text and a citation like [Returns & RMA Policy, p. 2]; cite it in your answer."""
        results = _search_documents(query, top_k)
        return {
            "query": query,
            "results": results,
            "instruction": "Answer only from these passages and cite each claim with its citation.",
        }

    @mcp.prompt(title="Daily operations briefing")
    def daily_ops_briefing(warehouse: str = "all") -> str:
        """A ready-made prompt that walks through late orders, low stock and credit risks."""
        scope = "all warehouses" if warehouse == "all" else f"warehouse {warehouse.upper()}"
        return (
            f"Prepare today's operations briefing for {scope}. Use get_open_orders (overdue_only=true), "
            "get_low_stock and get_customer_summary for any customer with late orders. Check the Order "
            "Fulfillment SOP and the Credit & Collections Policy with search_documents for what the team "
            "must do, and cite them. End with a prioritized action list with owners."
        )

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "version": __version__})

    return mcp


def run(transport: str = "stdio", host: str | None = None, port: int | None = None) -> None:
    settings = get_settings()
    mcp = create_server(settings)
    if transport == "stdio":
        mcp.run("stdio")
        return
    if not settings.auth_enabled and not settings.allow_insecure_http:
        raise SystemExit(
            "Refusing to start the HTTP transport without auth. Set MCP_DEV_TOKEN (local testing) or "
            "OAUTH_ISSUER/OAUTH_AUDIENCE/OAUTH_JWKS_URL (real deployments). For a throwaway local test only, "
            "set ALLOW_INSECURE_HTTP=true."
        )
    hosts = settings.allowed_hosts
    origins = [f"http://{h}" for h in hosts] + [f"https://{h}" for h in hosts]
    mcp.run(
        "streamable-http",
        host=host or settings.http_host,
        port=port or settings.http_port,
        transport_security=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins),
    )
