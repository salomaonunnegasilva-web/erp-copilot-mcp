-- Serra Industrial Supply: a fictional industrial distributor with three warehouses.
-- Comments matter: describe_table returns them, and they are what the model reads before writing SQL.
CREATE SCHEMA IF NOT EXISTS erp;
COMMENT ON SCHEMA erp IS 'Serra Industrial Supply ERP (synthetic demo data).';

CREATE TABLE erp.company_settings (
    company_name text    NOT NULL,
    currency     char(3) NOT NULL DEFAULT 'USD',
    as_of_date   date    NOT NULL
);
COMMENT ON TABLE erp.company_settings IS 'Single row. as_of_date is the snapshot date of the demo data; use erp.today() instead of CURRENT_DATE.';

CREATE FUNCTION erp.today() RETURNS date
LANGUAGE sql STABLE AS $$ SELECT as_of_date FROM erp.company_settings LIMIT 1 $$;
COMMENT ON FUNCTION erp.today() IS 'Snapshot date of the demo dataset. Use it instead of CURRENT_DATE for overdue/late logic.';

CREATE TABLE erp.warehouses (
    warehouse_id int     PRIMARY KEY,
    code         text    NOT NULL UNIQUE,
    name         text    NOT NULL,
    city         text    NOT NULL,
    country      char(2) NOT NULL
);
COMMENT ON TABLE erp.warehouses IS 'Distribution centers: BHZ (Belo Horizonte), SAO (Sao Paulo), HOU (Houston).';

CREATE TABLE erp.suppliers (
    supplier_id    int     PRIMARY KEY,
    name           text    NOT NULL,
    country        char(2) NOT NULL,
    lead_time_days int     NOT NULL
);
COMMENT ON TABLE erp.suppliers IS 'Preferred suppliers. lead_time_days is the quoted delivery lead time.';

CREATE TABLE erp.products (
    product_id    int           PRIMARY KEY,
    sku           text          NOT NULL UNIQUE,
    name          text          NOT NULL,
    category      text          NOT NULL,
    unit_price    numeric(12,2) NOT NULL,
    unit_cost     numeric(12,2) NOT NULL,
    reorder_point int           NOT NULL,
    reorder_qty   int           NOT NULL,
    supplier_id   int           NOT NULL REFERENCES erp.suppliers,
    discontinued  boolean       NOT NULL DEFAULT false
);
COMMENT ON TABLE erp.products IS 'Catalog. Categories: Fasteners, Bearings, Safety, Hydraulics, Electrical, Tools.';
COMMENT ON COLUMN erp.products.reorder_point IS 'Raise a PO when available qty (on hand - reserved) in a warehouse is at or below this value.';
COMMENT ON COLUMN erp.products.reorder_qty IS 'Standard purchase quantity for a replenishment PO.';
COMMENT ON COLUMN erp.products.discontinued IS 'Discontinued SKUs are never reordered and are excluded from low-stock reports.';

CREATE TABLE erp.customers (
    customer_id        int           PRIMARY KEY,
    name               text          NOT NULL,
    segment            text          NOT NULL,
    country            char(2)       NOT NULL,
    credit_limit       numeric(12,2) NOT NULL,
    payment_terms_days int           NOT NULL,
    on_credit_hold     boolean       NOT NULL DEFAULT false,
    created_at         date          NOT NULL
);
COMMENT ON TABLE erp.customers IS 'B2B customers. on_credit_hold = true blocks orders from being released to picking.';

CREATE TABLE erp.inventory (
    product_id   int NOT NULL REFERENCES erp.products,
    warehouse_id int NOT NULL REFERENCES erp.warehouses,
    qty_on_hand  int NOT NULL,
    qty_reserved int NOT NULL,
    PRIMARY KEY (product_id, warehouse_id)
);
COMMENT ON TABLE erp.inventory IS 'Stock per product and warehouse. Available = qty_on_hand - qty_reserved.';

CREATE TABLE erp.sales_orders (
    order_id      int  PRIMARY KEY,
    customer_id   int  NOT NULL REFERENCES erp.customers,
    warehouse_id  int  NOT NULL REFERENCES erp.warehouses,
    order_date    date NOT NULL,
    required_date date NOT NULL,
    status        text NOT NULL CHECK (status IN ('open', 'picking', 'shipped', 'invoiced', 'cancelled'))
);
COMMENT ON TABLE erp.sales_orders IS 'Order headers. Open orders = status open or picking. Late = required_date < erp.today() and still open.';

CREATE TABLE erp.sales_order_lines (
    order_id   int           NOT NULL REFERENCES erp.sales_orders,
    line_no    int           NOT NULL,
    product_id int           NOT NULL REFERENCES erp.products,
    qty        int           NOT NULL,
    unit_price numeric(12,2) NOT NULL,
    discount   numeric(4,2)  NOT NULL DEFAULT 0,
    PRIMARY KEY (order_id, line_no)
);
COMMENT ON COLUMN erp.sales_order_lines.discount IS 'Fraction, e.g. 0.05 = 5%. Line value = qty * unit_price * (1 - discount).';

CREATE TABLE erp.invoices (
    invoice_id   int           PRIMARY KEY,
    order_id     int           NOT NULL UNIQUE REFERENCES erp.sales_orders,
    customer_id  int           NOT NULL REFERENCES erp.customers,
    invoice_date date          NOT NULL,
    due_date     date          NOT NULL,
    amount       numeric(12,2) NOT NULL,
    paid_amount  numeric(12,2) NOT NULL DEFAULT 0,
    status       text          NOT NULL CHECK (status IN ('open', 'paid'))
);
COMMENT ON TABLE erp.invoices IS 'Accounts receivable. Overdue = status open and due_date < erp.today(). Balance = amount - paid_amount.';

CREATE TABLE erp.purchase_orders (
    po_id         int  PRIMARY KEY,
    supplier_id   int  NOT NULL REFERENCES erp.suppliers,
    warehouse_id  int  NOT NULL REFERENCES erp.warehouses,
    order_date    date NOT NULL,
    expected_date date NOT NULL,
    status        text NOT NULL CHECK (status IN ('draft', 'sent', 'received', 'cancelled'))
);
COMMENT ON TABLE erp.purchase_orders IS 'Replenishment POs. Open POs = status draft or sent.';

CREATE TABLE erp.purchase_order_lines (
    po_id      int           NOT NULL REFERENCES erp.purchase_orders,
    line_no    int           NOT NULL,
    product_id int           NOT NULL REFERENCES erp.products,
    qty        int           NOT NULL,
    unit_cost  numeric(12,2) NOT NULL,
    PRIMARY KEY (po_id, line_no)
);

CREATE VIEW erp.order_totals AS
SELECT o.order_id,
       o.customer_id,
       o.status,
       ROUND(SUM(l.qty * l.unit_price * (1 - l.discount)), 2) AS order_value
FROM erp.sales_orders o
JOIN erp.sales_order_lines l USING (order_id)
GROUP BY o.order_id, o.customer_id, o.status;
COMMENT ON VIEW erp.order_totals IS 'Order value per order (after line discounts).';

CREATE INDEX ON erp.sales_orders (customer_id);
CREATE INDEX ON erp.sales_orders (status, required_date);
CREATE INDEX ON erp.sales_order_lines (product_id);
CREATE INDEX ON erp.invoices (customer_id, status);
CREATE INDEX ON erp.purchase_order_lines (product_id);

-- Read-only access for the MCP server role.
GRANT USAGE ON SCHEMA erp TO copilot_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA erp TO copilot_ro;
GRANT EXECUTE ON FUNCTION erp.today() TO copilot_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA erp GRANT SELECT ON TABLES TO copilot_ro;
