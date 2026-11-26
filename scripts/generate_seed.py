#!/usr/bin/env python3
"""Generate deterministic synthetic ERP data for Serra Industrial Supply (a fictional company).

Usage:
    python scripts/generate_seed.py > db/init/02_seed.sql

The output is fully deterministic (fixed RNG seed and snapshot date), so eval oracles and demo
answers stay stable. Company, customer and supplier names are invented.
"""

from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

AS_OF = date(2026, 11, 30)
START = date(2026, 6, 1)
rng = random.Random(20261130)

WAREHOUSES = [
    (1, "BHZ", "Belo Horizonte DC", "Belo Horizonte", "BR"),
    (2, "SAO", "Sao Paulo DC", "Sao Paulo", "BR"),
    (3, "HOU", "Houston DC", "Houston", "US"),
]

SUPPLIERS = [
    (1, "Ferro Forte Metais", "BR", 10),
    (2, "Atlas Bearings Co.", "US", 28),
    (3, "Guardian Safety Supply", "US", 14),
    (4, "HydraFlow Components", "DE", 35),
    (5, "Volt Electric Parts", "MX", 21),
    (6, "Precision Tools Ltd.", "CA", 18),
]

# category -> (sku prefix, supplier_id, [(name, unit_price)])
CATALOG = {
    "Fasteners": (
        "FST",
        1,
        [
            ("Hex Bolt M8x40 Grade 8.8 (box of 100)", 18.50),
            ("Hex Bolt M10x50 Grade 8.8 (box of 100)", 26.00),
            ("Hex Bolt M12x60 Grade 10.9 (box of 50)", 31.00),
            ("Nylon Lock Nut M10 (box of 100)", 9.80),
            ("Flat Washer M12 Zinc (box of 200)", 7.40),
            ("Anchor Bolt 1/2in x 6in (box of 25)", 42.00),
            ("Self-Drilling Screw #10 (box of 500)", 21.00),
            ("Threaded Rod M16 x 1m", 6.90),
        ],
    ),
    "Bearings": (
        "BRG",
        2,
        [
            ("Deep Groove Ball Bearing 6204-2RS", 7.20),
            ("Deep Groove Ball Bearing 6205-2RS", 8.90),
            ("Tapered Roller Bearing 30206", 24.50),
            ("Pillow Block Bearing UCP205", 19.90),
            ("Spherical Roller Bearing 22210", 88.00),
            ("Needle Roller Bearing HK2016", 4.60),
            ("Angular Contact Bearing 7205", 37.00),
            ("Bearing Grease EP2 400g", 9.50),
        ],
    ),
    "Safety": (
        "SAF",
        3,
        [
            ("Nitrile Gloves L (box of 100)", 14.90),
            ("Cut-Resistant Gloves A4 (pair)", 11.50),
            ("Safety Glasses Clear Anti-Fog", 6.20),
            ("Hard Hat Class E White", 17.80),
            ("Hi-Vis Vest Class 2", 9.90),
            ("Foam Earplugs (box of 200)", 24.00),
            ("Half-Face Respirator P100", 38.00),
            ("Safety Harness Full Body", 129.00),
        ],
    ),
    "Hydraulics": (
        "HYD",
        4,
        [
            ("Hydraulic Hose 1/2in 3000psi (custom cut, per m)", 12.40),
            ("Hydraulic Hose 3/4in 3000psi (custom cut, per m)", 16.80),
            ("Quick Coupler 1/2in Flat Face", 29.00),
            ("Hydraulic Filter Element 10 micron", 46.00),
            ("Gear Pump 11cc", 289.00),
            ("Directional Control Valve 4/3", 412.00),
            ("Hydraulic Oil ISO 46 (20 L)", 96.00),
            ("Pressure Gauge 0-5000psi", 33.00),
        ],
    ),
    "Electrical": (
        "ELC",
        5,
        [
            ("Contactor 3P 25A 24VDC Coil", 54.00),
            ("Circuit Breaker 2P 16A", 23.00),
            ("Motor Protection Relay 9-13A", 61.00),
            ("Cable Gland M20 IP68 (pack of 10)", 15.50),
            ("Industrial Plug 32A 3P+E", 27.00),
            ("Proximity Sensor M18 PNP", 44.00),
            ("Control Cable 4x1.5mm2 (per m)", 2.90),
            ("LED Panel Indicator 22mm Green", 5.40),
        ],
    ),
    "Tools": (
        "TLS",
        6,
        [
            ("Torque Wrench 1/2in 40-200Nm", 189.00),
            ("Cordless Drill 18V Kit", 249.00),
            ("Socket Set 1/2in 24pc", 119.00),
            ("Digital Multimeter CAT III", 89.00),
            ("Bearing Puller 3-Jaw 150mm", 74.00),
            ("Pipe Wrench 18in", 39.00),
            ("Insulated Screwdriver Set 7pc", 58.00),
            ("Laser Distance Meter 50m", 99.00),
        ],
    ),
}
DISCONTINUED = {"Needle Roller Bearing HK2016", "LED Panel Indicator 22mm Green"}

# (name, segment, country, credit_limit, payment_terms_days, on_credit_hold)
CUSTOMERS = [
    ("Cerrado Mining Services", "Mining", "BR", 120000, 30, True),
    ("Gulf Coast Fabrication", "Manufacturing", "US", 80000, 30, True),
    ("Altiplano Copper Works", "Mining", "CL", 150000, 45, True),
    ("Riverside Water Utility", "Utilities", "US", 60000, 30, False),
    ("Itabira Steel Structures", "Construction", "BR", 90000, 30, False),
    ("Lone Star Pipeline Services", "Oil & Gas", "US", 140000, 45, False),
    ("Monterrey Auto Components", "Manufacturing", "MX", 70000, 30, False),
    ("Pampulha Construction Group", "Construction", "BR", 50000, 30, False),
    ("Great Lakes Packaging", "Manufacturing", "US", 65000, 30, False),
    ("Serra Azul Agro Machinery", "Manufacturing", "BR", 40000, 30, False),
    ("Prairie Wind Energy", "Utilities", "CA", 85000, 45, False),
    ("Bayou Marine Repair", "Oil & Gas", "US", 30000, 30, False),
    ("Vale Verde Cement", "Construction", "BR", 110000, 60, False),
    ("Sonora Mining Supply", "Distributor", "MX", 95000, 30, False),
    ("Cascade Food Processing", "Manufacturing", "US", 45000, 30, False),
    ("Atacama Solar Builders", "Construction", "CL", 55000, 30, False),
    ("Ontario Rail Maintenance", "Utilities", "CA", 75000, 45, False),
    ("Minas Hydro Power", "Utilities", "BR", 130000, 45, False),
    ("Permian Basin Drilling", "Oil & Gas", "US", 150000, 30, False),
    ("Parana Pulp & Paper", "Manufacturing", "BR", 100000, 45, False),
    ("Desert Ridge HVAC", "Construction", "US", 25000, 30, False),
    ("Bajio Plastics Molding", "Manufacturing", "MX", 35000, 30, False),
    ("Cobalt Valley Electric Co-op", "Utilities", "US", 70000, 30, False),
    ("Ipatinga Industrial Services", "Distributor", "BR", 60000, 30, False),
]
# A customer with a recent overdue invoice (under 30 days): reminder stage, not on hold.
SLOW_PAYER = "Bayou Marine Repair"


def money(x: float | Decimal) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def q(v) -> str:
    """SQL literal."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, Decimal)):
        return str(v)
    if isinstance(v, float):
        return str(money(v))
    if isinstance(v, date):
        return f"'{v.isoformat()}'"
    return "'" + str(v).replace("'", "''") + "'"


def insert(table: str, cols: list[str], rows: list[tuple], out: list[str]) -> None:
    if not rows:
        return
    out.append(f"INSERT INTO erp.{table} ({', '.join(cols)}) VALUES")
    body = [f"  ({', '.join(q(v) for v in r)})" for r in rows]
    out.append(",\n".join(body) + ";\n")


def build() -> str:
    out: list[str] = [
        "-- Generated by scripts/generate_seed.py. Do not edit by hand; re-run the script instead.",
        "-- All names are fictional. Snapshot date: " + AS_OF.isoformat(),
        "",
    ]
    insert(
        "company_settings", ["company_name", "currency", "as_of_date"], [("Serra Industrial Supply", "USD", AS_OF)], out
    )
    insert("warehouses", ["warehouse_id", "code", "name", "city", "country"], WAREHOUSES, out)
    insert("suppliers", ["supplier_id", "name", "country", "lead_time_days"], SUPPLIERS, out)

    # ---------------- products ----------------
    products = []  # dicts
    pid = 0
    for category, (prefix, supplier_id, items) in CATALOG.items():
        for i, (name, price) in enumerate(items, start=1):
            pid += 1
            cost = money(price * rng.uniform(0.55, 0.72))
            if price < 15:
                rp = rng.randint(40, 80)
            elif price < 60:
                rp = rng.randint(15, 40)
            elif price < 150:
                rp = rng.randint(6, 15)
            else:
                rp = rng.randint(3, 8)
            products.append(
                dict(
                    product_id=pid,
                    sku=f"{prefix}-{1000 + i}",
                    name=name,
                    category=category,
                    unit_price=money(price),
                    unit_cost=cost,
                    reorder_point=rp,
                    reorder_qty=rp * rng.randint(2, 3),
                    supplier_id=supplier_id,
                    discontinued=name in DISCONTINUED,
                )
            )
    insert(
        "products",
        [
            "product_id",
            "sku",
            "name",
            "category",
            "unit_price",
            "unit_cost",
            "reorder_point",
            "reorder_qty",
            "supplier_id",
            "discontinued",
        ],
        [tuple(p.values()) for p in products],
        out,
    )

    # ---------------- customers ----------------
    customers = []
    for cid, (name, seg, country, limit, terms, hold) in enumerate(CUSTOMERS, start=1):
        created = date(2019, 1, 1) + timedelta(days=rng.randint(0, 2000))
        customers.append(
            dict(
                customer_id=cid,
                name=name,
                segment=seg,
                country=country,
                credit_limit=money(limit),
                payment_terms_days=terms,
                on_credit_hold=hold,
                created_at=created,
            )
        )
    insert(
        "customers",
        [
            "customer_id",
            "name",
            "segment",
            "country",
            "credit_limit",
            "payment_terms_days",
            "on_credit_hold",
            "created_at",
        ],
        [tuple(c.values()) for c in customers],
        out,
    )

    # ---------------- inventory ----------------
    pairs = [(p["product_id"], w[0]) for p in products for w in WAREHOUSES]
    forced_low = set(rng.sample(pairs, 12))
    # make sure one discontinued item is low (it must NOT appear in the low-stock report)
    disc = next(p for p in products if p["discontinued"])
    forced_low.add((disc["product_id"], 1))
    inventory = []
    for p in products:
        rp = p["reorder_point"]
        for w in WAREHOUSES:
            key = (p["product_id"], w[0])
            if key in forced_low:
                on_hand = rng.randint(0, rp)
                reserved = rng.randint(0, on_hand // 2) if on_hand else 0
            else:
                reserved = rng.randint(0, max(1, rp // 3))
                on_hand = rp + reserved + rng.randint(1, rp * 3)
            inventory.append((p["product_id"], w[0], on_hand, reserved))
    insert("inventory", ["product_id", "warehouse_id", "qty_on_hand", "qty_reserved"], inventory, out)

    # ---------------- sales orders, lines, invoices ----------------
    active = [p for p in products if not p["discontinued"]]
    orders, lines, invoices = [], [], []
    oid, iid = 10000, 50000
    days_span = (AS_OF - START).days
    for c in customers:
        n_orders = rng.randint(5, 11)
        for n in range(n_orders):
            oid += 1
            # skew order dates toward the snapshot date so there is a realistic open-order book
            order_date = START + timedelta(days=min(days_span - 1, int(days_span * rng.random() ** 0.7)))
            if c["on_credit_hold"] and n == n_orders - 1:
                order_date = AS_OF - timedelta(days=rng.randint(3, 12))  # a recent order stuck by the hold
            age = (AS_OF - order_date).days
            if c["country"] == "BR":
                wh = rng.choice([1, 2])
            elif c["country"] == "CL":
                wh = rng.choice([2, 3])
            else:
                wh = 3
            r = rng.random()
            if age > 45:
                status = "cancelled" if r < 0.05 else "invoiced"
            elif age > 21:
                status = "cancelled" if r < 0.05 else "open" if r < 0.13 else "shipped" if r < 0.33 else "invoiced"
            elif age > 7:
                status = "cancelled" if r < 0.05 else "open" if r < 0.40 else "picking" if r < 0.60 else "shipped"
            else:
                status = "open" if r < 0.70 else "picking"
            if c["on_credit_hold"] and (status == "picking" or n == n_orders - 1):
                status = "open"  # held orders are never released to picking
            required = order_date + timedelta(days=rng.randint(5, 14))
            orders.append((oid, c["customer_id"], wh, order_date, required, status))

            total = Decimal("0")
            for line_no, p in enumerate(rng.sample(active, rng.randint(1, 4)), start=1):
                qty = rng.randint(5, 40) if p["unit_price"] < 60 else rng.randint(1, 4)
                disc_r = rng.random()
                discount = Decimal("0.10") if disc_r < 0.05 else Decimal("0.05") if disc_r < 0.20 else Decimal("0")
                lines.append((oid, line_no, p["product_id"], qty, p["unit_price"], discount))
                total += money(qty * p["unit_price"] * (1 - discount))

            if status == "invoiced":
                iid += 1
                inv_date = order_date + timedelta(days=rng.randint(2, 7))
                due = inv_date + timedelta(days=c["payment_terms_days"])
                days_past_due = (AS_OF - due).days
                if c["on_credit_hold"] and 31 <= days_past_due <= 120:
                    paid = Decimal("0")  # the reason they are on hold
                elif c["name"] == SLOW_PAYER and 5 <= days_past_due <= 25:
                    paid = Decimal("0")  # overdue, but still under the 30-day hold threshold
                elif days_past_due > 0:
                    paid = total
                else:
                    paid = total if rng.random() < 0.15 else Decimal("0")
                invoices.append(
                    (iid, oid, c["customer_id"], inv_date, due, total, paid, "paid" if paid >= total else "open")
                )

    insert(
        "sales_orders",
        ["order_id", "customer_id", "warehouse_id", "order_date", "required_date", "status"],
        orders,
        out,
    )
    insert("sales_order_lines", ["order_id", "line_no", "product_id", "qty", "unit_price", "discount"], lines, out)
    insert(
        "invoices",
        ["invoice_id", "order_id", "customer_id", "invoice_date", "due_date", "amount", "paid_amount", "status"],
        invoices,
        out,
    )

    # ---------------- purchase orders ----------------
    pos, po_lines = [], []
    po_id = 7000
    by_id = {p["product_id"]: p for p in products}
    low_active = sorted(k for k in forced_low if not by_id[k[0]]["discontinued"])
    # roughly half of the low-stock items already have an open PO on the way
    for product_id, wh in low_active[::2]:
        p = by_id[product_id]
        po_id += 1
        od = AS_OF - timedelta(days=rng.randint(1, 6))
        lead = SUPPLIERS[p["supplier_id"] - 1][3]
        pos.append((po_id, p["supplier_id"], wh, od, od + timedelta(days=lead), rng.choice(["draft", "sent"])))
        po_lines.append((po_id, 1, product_id, p["reorder_qty"], p["unit_cost"]))
    # historical, already-received POs
    for _ in range(14):
        po_id += 1
        p = rng.choice(active)
        wh = rng.choice([1, 2, 3])
        od = START + timedelta(days=rng.randint(0, days_span - 40))
        lead = SUPPLIERS[p["supplier_id"] - 1][3]
        pos.append((po_id, p["supplier_id"], wh, od, od + timedelta(days=lead), "received"))
        po_lines.append((po_id, 1, p["product_id"], p["reorder_qty"], p["unit_cost"]))
    insert(
        "purchase_orders", ["po_id", "supplier_id", "warehouse_id", "order_date", "expected_date", "status"], pos, out
    )
    insert("purchase_order_lines", ["po_id", "line_no", "product_id", "qty", "unit_cost"], po_lines, out)

    out.append("ANALYZE;")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(build())
