# Inventory Control & Reorder SOP

Document ID: SOP-INV-002 | Version 3.1 | Owner: Inventory Planning | Effective: 2026-03-01

## 1. Purpose and scope

This procedure defines how Serra Industrial Supply keeps stock available in its three distribution centers (BHZ - Belo Horizonte, SAO - Sao Paulo, HOU - Houston) without carrying excess inventory. It applies to every active SKU in the ERP.

## 2. Key definitions

- **Quantity on hand**: units physically in the warehouse, as recorded in the ERP.
- **Quantity reserved**: units allocated to sales orders in open or picking status.
- **Quantity available** = quantity on hand minus quantity reserved. All reorder decisions use quantity available, never quantity on hand alone.
- **Reorder point**: the available quantity at which a replenishment purchase order must be raised. Each SKU has one reorder point, and it applies separately to each warehouse.
- **Reorder quantity**: the standard purchase quantity for a SKU, set by Inventory Planning and reviewed every quarter.

## 3. Responsibilities

The Inventory Planner for each warehouse owns stock levels for that site. The Operations Manager approves exceptions to this SOP. Finance approves inventory adjustments above the thresholds in section 6.

<!-- pagebreak -->

## 4. Reorder procedure

1. Every business morning the planner reviews the low-stock report (available quantity at or below the reorder point).
2. Before raising a new purchase order, the planner checks open purchase orders (status draft or sent) for the same SKU and warehouse. If the open PO quantity already covers the shortfall, no new order is placed.
3. Otherwise, the planner raises a purchase order for the standard reorder quantity within one business day of the SKU reaching its reorder point.
4. Purchase orders go to the SKU's preferred supplier. A substitute supplier may be used only when the preferred supplier cannot deliver within its stated lead time, and the reason must be recorded on the PO.

## 5. Expedited replenishment

When a supplier's lead time is longer than 21 days and a stock-out is expected within 7 days, the planner may request expedited freight. Expedite costs above USD 500 per purchase order require written approval from the Operations Manager before the order is placed. Every expedite request must list the customer orders at risk.

<!-- pagebreak -->

## 6. Cycle counts and adjustments

Stock accuracy is maintained through cycle counting instead of an annual full count:

- **A items** (top 20% of SKUs by annual sales value) are counted monthly.
- **B items** (the next 30%) are counted quarterly.
- **C items** (the remaining 50%) are counted twice a year.

A count variance within plus or minus 2% or 5 units, whichever is greater, is accepted and adjusted by the planner. Larger variances require a recount by a second team member. Any single adjustment worth more than USD 1,000 at standard cost requires Finance approval.

## 7. Discontinued items

SKUs flagged as discontinued are never reordered. Remaining stock is sold through at current prices, and any units left after 180 days are written off with Finance approval. Discontinued SKUs are excluded from the low-stock report.
