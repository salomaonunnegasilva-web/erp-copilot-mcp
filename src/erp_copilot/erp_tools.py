"""ERP tool logic. Plain functions (no MCP imports) so the server, the evals and the tests share one implementation."""

from __future__ import annotations

from typing import Any

from psycopg import sql

from .config import get_settings
from .db import fetch_all
from .sql_guard import SQLGuardError, check_sql

OPEN_STATUSES = ("open", "picking")


def _as_of() -> str:
    _, rows = fetch_all("SELECT erp.today() AS as_of")
    return rows[0]["as_of"]


# ---------------------------------------------------------------- schema discovery


def list_tables() -> dict[str, Any]:
    _, rows = fetch_all("""
        SELECT c.relname AS table,
               CASE c.relkind WHEN 'v' THEN 'view' ELSE 'table' END AS kind,
               obj_description(c.oid, 'pg_class') AS description,
               GREATEST(c.reltuples, 0)::bigint AS approx_rows
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'erp' AND c.relkind IN ('r', 'v')
        ORDER BY c.relkind, c.relname
    """)
    return {
        "schema": "erp",
        "as_of": _as_of(),
        "tables": rows,
        "hint": "Use describe_table(table) before writing SQL. Use erp.today() instead of CURRENT_DATE.",
    }


def describe_table(table: str) -> dict[str, Any]:
    _, known = fetch_all("""
        SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'erp' AND c.relkind IN ('r', 'v')
    """)
    names = {r["relname"] for r in known}
    table = table.strip().removeprefix("erp.").lower()
    if table not in names:
        return {"error": f"Unknown table {table!r}. Known tables: {', '.join(sorted(names))}."}
    regclass = f"erp.{table}"
    _, columns = fetch_all(
        """
        SELECT a.attname AS column, format_type(a.atttypid, a.atttypmod) AS type,
               NOT a.attnotnull AS nullable, col_description(a.attrelid, a.attnum) AS description
        FROM pg_attribute a
        WHERE a.attrelid = %(t)s::regclass AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY a.attnum
    """,
        {"t": regclass},
    )
    _, pk = fetch_all(
        """
        SELECT a.attname AS column FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
        WHERE i.indrelid = %(t)s::regclass AND i.indisprimary
    """,
        {"t": regclass},
    )
    _, fks = fetch_all(
        """
        SELECT conname AS name, pg_get_constraintdef(oid) AS definition FROM pg_constraint
        WHERE conrelid = %(t)s::regclass AND contype = 'f' ORDER BY conname
    """,
        {"t": regclass},
    )
    _, sample = fetch_all(sql.SQL("SELECT * FROM {} LIMIT 3").format(sql.Identifier("erp", table)).as_string())
    _, desc = fetch_all("SELECT obj_description(%(t)s::regclass, 'pg_class') AS d", {"t": regclass})
    return {
        "table": f"erp.{table}",
        "description": desc[0]["d"],
        "columns": columns,
        "primary_key": [r["column"] for r in pk],
        "foreign_keys": fks,
        "sample_rows": sample,
    }


# ---------------------------------------------------------------- guarded SQL


def run_readonly_query(query: str, limit: int = 100) -> dict[str, Any]:
    settings = get_settings()
    try:
        guarded = check_sql(query, limit=min(limit, settings.max_rows), max_limit=settings.max_rows)
    except SQLGuardError as e:
        return {"denied": True, "reason": str(e)}
    try:
        columns, rows = fetch_all(guarded.sql)
    except Exception as e:  # syntax errors, unknown columns, permission denied, timeouts
        message = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        return {"denied": False, "error": f"{type(e).__name__}: {message}"}
    truncated = len(rows) > guarded.limit
    rows = rows[: guarded.limit]
    return {"denied": False, "columns": columns, "rows": rows, "row_count": len(rows), "truncated": truncated}


# ---------------------------------------------------------------- business tools


def get_open_orders(
    customer: str | None = None, warehouse: str | None = None, overdue_only: bool = False, limit: int = 50
) -> dict[str, Any]:
    _, rows = fetch_all(
        """
        SELECT o.order_id, c.name AS customer, c.on_credit_hold, w.code AS warehouse, o.status,
               o.order_date, o.required_date,
               t.order_value,
               (o.required_date < erp.today()) AS is_late,
               GREATEST(erp.today() - o.required_date, 0) AS days_late
        FROM erp.sales_orders o
        JOIN erp.customers c USING (customer_id)
        JOIN erp.warehouses w USING (warehouse_id)
        JOIN erp.order_totals t USING (order_id)
        WHERE o.status IN ('open', 'picking')
          AND (%(customer)s::text IS NULL OR c.name ILIKE '%%' || %(customer)s || '%%'
               OR c.customer_id::text = %(customer)s)
          AND (%(warehouse)s::text IS NULL OR w.code = upper(%(warehouse)s))
          AND (NOT %(overdue)s OR o.required_date < erp.today())
        ORDER BY o.required_date, o.order_id
    """,
        {"customer": customer, "warehouse": warehouse, "overdue": overdue_only},
    )
    total_value = round(sum(r["order_value"] for r in rows), 2)
    return {
        "as_of": _as_of(),
        "filters": {"customer": customer, "warehouse": warehouse, "overdue_only": overdue_only},
        "row_count": len(rows[:limit]),
        "total_open_orders": len(rows),
        "total_open_value": total_value,
        "late_orders": sum(1 for r in rows if r["is_late"]),
        "orders": rows[:limit],
        "truncated": len(rows) > limit,
    }


def get_low_stock(warehouse: str | None = None, limit: int = 100) -> dict[str, Any]:
    _, rows = fetch_all(
        """
        SELECT p.sku, p.name, p.category, w.code AS warehouse,
               i.qty_on_hand, i.qty_reserved, (i.qty_on_hand - i.qty_reserved) AS qty_available,
               p.reorder_point, p.reorder_qty,
               COALESCE(po.open_po_qty, 0) AS open_po_qty,
               s.name AS supplier, s.lead_time_days,
               (COALESCE(po.open_po_qty, 0) = 0) AS needs_po
        FROM erp.inventory i
        JOIN erp.products p USING (product_id)
        JOIN erp.warehouses w USING (warehouse_id)
        JOIN erp.suppliers s ON s.supplier_id = p.supplier_id
        LEFT JOIN (
            SELECT pol.product_id, po.warehouse_id, SUM(pol.qty) AS open_po_qty
            FROM erp.purchase_orders po
            JOIN erp.purchase_order_lines pol USING (po_id)
            WHERE po.status IN ('draft', 'sent')
            GROUP BY pol.product_id, po.warehouse_id
        ) po ON po.product_id = i.product_id AND po.warehouse_id = i.warehouse_id
        WHERE NOT p.discontinued
          AND (i.qty_on_hand - i.qty_reserved) <= p.reorder_point
          AND (%(warehouse)s::text IS NULL OR w.code = upper(%(warehouse)s))
        ORDER BY (i.qty_on_hand - i.qty_reserved) - p.reorder_point, p.sku, w.code
    """,
        {"warehouse": warehouse},
    )
    return {
        "as_of": _as_of(),
        "filters": {"warehouse": warehouse},
        "rule": "qty_available = qty_on_hand - qty_reserved <= reorder_point (discontinued SKUs excluded)",
        "row_count": len(rows[:limit]),
        "total_low_stock": len(rows),
        "needs_po_count": sum(1 for r in rows if r["needs_po"]),
        "items": rows[:limit],
        "truncated": len(rows) > limit,
    }


def get_customer_summary(customer: str) -> dict[str, Any]:
    _, matches = fetch_all(
        """
        SELECT customer_id, name FROM erp.customers
        WHERE name ILIKE '%%' || %(c)s || '%%' OR customer_id::text = %(c)s
        ORDER BY name
    """,
        {"c": customer.strip()},
    )
    if not matches:
        return {"error": f"No customer matches {customer!r}."}
    exact = [m for m in matches if m["name"].lower() == customer.strip().lower()]
    if len(matches) > 1 and not exact:
        return {
            "error": "More than one customer matches; ask again with one of these names.",
            "matches": [m["name"] for m in matches],
        }
    cid = (exact or matches)[0]["customer_id"]

    _, prof = fetch_all(
        """
        SELECT customer_id, name, segment, country, credit_limit, payment_terms_days, on_credit_hold
        FROM erp.customers WHERE customer_id = %(id)s
    """,
        {"id": cid},
    )
    _, orders = fetch_all(
        """
        SELECT COUNT(*) FILTER (WHERE o.status IN ('open', 'picking')) AS open_count,
               COALESCE(SUM(t.order_value) FILTER (WHERE o.status IN ('open', 'picking')), 0) AS open_value,
               COUNT(*) FILTER (WHERE o.status IN ('open', 'picking') AND o.required_date < erp.today()) AS late_count,
               MAX(o.order_date) AS last_order_date,
               COUNT(*) FILTER (WHERE o.order_date > erp.today() - 90 AND o.status <> 'cancelled')
                   AS orders_last_90_days
        FROM erp.sales_orders o JOIN erp.order_totals t USING (order_id)
        WHERE o.customer_id = %(id)s
    """,
        {"id": cid},
    )
    _, inv = fetch_all(
        """
        SELECT COALESCE(SUM(amount - paid_amount) FILTER (WHERE status = 'open'), 0) AS open_balance,
               COUNT(*) FILTER (WHERE status = 'open' AND due_date < erp.today()) AS overdue_count,
               COALESCE(SUM(amount - paid_amount) FILTER (WHERE status = 'open' AND due_date < erp.today()), 0)
                   AS overdue_amount,
               COALESCE(MAX(erp.today() - due_date) FILTER (WHERE status = 'open' AND due_date < erp.today()), 0)
                   AS oldest_overdue_days,
               COALESCE(SUM(amount) FILTER (WHERE invoice_date > erp.today() - 365), 0) AS invoiced_last_365_days
        FROM erp.invoices WHERE customer_id = %(id)s
    """,
        {"id": cid},
    )
    p, o, i = prof[0], orders[0], inv[0]
    exposure = round(i["open_balance"] + o["open_value"], 2)
    flags = []
    if p["on_credit_hold"]:
        flags.append("On credit hold: orders are not released to picking.")
    if i["oldest_overdue_days"] > 30:
        flags.append(f"Invoice more than 30 days past due (oldest: {i['oldest_overdue_days']} days).")
    elif i["overdue_count"]:
        flags.append(f"{i['overdue_count']} invoice(s) past due, oldest {i['oldest_overdue_days']} days.")
    if exposure > p["credit_limit"]:
        flags.append("Open balance plus open orders exceeds the credit limit.")
    if o["late_count"]:
        flags.append(f"{o['late_count']} open order(s) past their required date.")
    return {
        "as_of": _as_of(),
        "profile": p,
        "open_orders": {"count": o["open_count"], "value": round(o["open_value"], 2), "late": o["late_count"]},
        "invoices": {
            "open_balance": round(i["open_balance"], 2),
            "overdue_count": i["overdue_count"],
            "overdue_amount": round(i["overdue_amount"], 2),
            "oldest_overdue_days": i["oldest_overdue_days"],
            "invoiced_last_365_days": round(i["invoiced_last_365_days"], 2),
        },
        "credit": {
            "limit": p["credit_limit"],
            "exposure": exposure,
            "available": round(p["credit_limit"] - exposure, 2),
        },
        "activity": {"last_order_date": o["last_order_date"], "orders_last_90_days": o["orders_last_90_days"]},
        "flags": flags,
    }
