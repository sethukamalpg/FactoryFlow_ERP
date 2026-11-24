# FactoryFlow ERP Design Note

## Data model

The core entities are users, customers, suppliers, items, product variants, BOM versions, purchases, sales orders, invoices, production runs, stock movements and audit logs.

A product variant links a finished item to a BOM and pack size. A BOM version owns raw-material and packaging lines, so recipe changes preserve historical runs. Orders link to immutable invoice lines after approval. Purchases and production create source transactions for inventory movements.

## Stock computation

`closing stock = opening stock + receipts - issues/sales +/- adjustments`.

Every movement is stored in `stock_ledger` with item, quantity in base unit, unit cost, batch/expiry information, source type and source reference. Live balances are computed or reconciled from ledger entries and FIFO cost layers are never replaced by an editable quantity.

Purchases receive stock and create FIFO layers. Production consumes raw materials and packaging, adds finished goods, and records variances. Dispatch reduces finished goods and records batch allocation. Posted invoices and production financial fields are protected from mutation.

## BOM and variance

Each BOM version contains standard base-unit quantities and a base yield. A run may issue actual quantities. The system converts display units to base units, calculates expected output by the selected variant, and compares raw-material, yield, pouch and carton variances against the configured 3% tolerance. Yield loss and significant consumption deviations are flagged.

## Costing

Raw materials and packaging are valued with FIFO purchase cost layers. Labour and power/gas overhead are entered per run. The system allocates run overhead to good packets and recalculates batch cost if labour or overhead is patched:

`cost per packet = (FIFO material cost + labour + overhead) / good packets`

This is an approximate unit cost for production decisions and margin reporting, not an audited statutory valuation.
