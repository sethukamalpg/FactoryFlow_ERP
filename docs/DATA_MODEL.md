# FactoryFlow ERP — Business Data Model & ER Architecture

This document maps all 25 factory business entities to the normalized relational schema across PostgreSQL (Supabase production / Alembic migrations) and SQLAlchemy 2.0 ORM (`backend/app/models/`).

---

## 1. Entity-Relationship Diagram

```mermaid
erDiagram
    users {
        uuid id PK
        string username UK
        string email UK
        string role
        string firebase_uid UK
        boolean is_active
    }
    suppliers {
        uuid id PK
        string name
        string gstin
        string state_code
        boolean is_active
    }
    customers {
        uuid id PK
        string name
        string customer_type
        string state_code
        string gstin
        numeric credit_limit
        boolean is_active
    }
    items {
        uuid id PK
        string sku UK
        string name
        string item_type
        string base_unit
        string display_unit
        numeric conversion_factor
        numeric reorder_level
        numeric gst_rate
        string hsn_code
    }
    product_variants {
        uuid id PK
        uuid item_id FK
        uuid bom_id FK
        numeric pack_weight_g
        numeric packets_per_carton
        numeric selling_price
        int shelf_life_days
    }
    boms {
        uuid id PK
        string name
        boolean is_active
    }
    bom_versions {
        uuid id PK
        uuid bom_id FK
        int version_number
        numeric base_yield_weight_g
        numeric variance_threshold_pct
        boolean is_active
    }
    bom_lines {
        uuid id PK
        uuid bom_version_id FK
        uuid item_id FK
        numeric qty_per_batch
    }
    packaging_bom_lines {
        uuid id PK
        uuid bom_version_id FK
        uuid product_variant_id FK
        uuid item_id FK
        numeric qty_per_packet
    }
    purchases {
        uuid id PK
        uuid supplier_id FK
        uuid created_by FK
        date purchase_date
        string reference_no
        numeric total_amount
        string status
    }
    purchase_lines {
        uuid id PK
        uuid purchase_id FK
        uuid item_id FK
        numeric qty_base
        numeric unit_cost_base
        numeric line_total
        string batch_code
        date expiry_date
    }
    production_runs {
        uuid id PK
        uuid bom_version_id FK
        uuid product_variant_id FK
        uuid created_by FK
        string status
        int planned_packets
        int good_output_packets
        int damaged_pouches
        int cartons_used
        numeric scrap_qty_base
        numeric labour_cost
        numeric overhead_cost
        numeric total_batch_cost
        numeric unit_cost_base
        numeric cost_per_packet
        string batch_code
        date run_date
        date expiry_date
    }
    production_consumptions {
        uuid id PK
        uuid production_run_id FK
        uuid item_id FK
        numeric planned_qty_base
        numeric actual_qty_base
        numeric unit_cost_base
    }
    production_variances {
        uuid id PK
        uuid production_run_id FK
        uuid item_id FK
        string variance_type
        numeric planned_qty
        numeric actual_qty
        numeric variance_pct
        boolean is_flagged
    }
    stock_ledger {
        uuid id PK
        uuid item_id FK
        numeric qty_delta_base
        numeric unit_cost_base
        string txn_type
        string batch_code
        string ref_type
        uuid ref_id
        uuid created_by FK
        datetime created_at
    }
    fifo_cost_layers {
        uuid id PK
        uuid item_id FK
        numeric initial_qty_base
        numeric remaining_qty_base
        numeric unit_cost_base
        string batch_code
        date expiry_date
        string ref_type
        uuid ref_id
    }
    fifo_layer_consumptions {
        uuid id PK
        uuid fifo_cost_layer_id FK
        string ref_type
        uuid ref_id
        numeric qty_consumed_base
        numeric unit_cost_base
    }
    stock_adjustments {
        uuid id PK
        uuid item_id FK
        uuid created_by FK
        numeric qty_delta_base
        string reason
    }
    sales_orders {
        uuid id PK
        uuid customer_id FK
        uuid created_by FK
        date order_date
        string status
        numeric shortage_qty
    }
    sales_order_lines {
        uuid id PK
        uuid sales_order_id FK
        uuid item_id FK
        numeric qty_ordered
        numeric unit_price
    }
    invoices {
        uuid id PK
        uuid sales_order_id FK
        uuid customer_id FK
        uuid created_by FK
        string invoice_number UK
        date invoice_date
        string status
        numeric taxable_amount
        numeric cgst_amount
        numeric sgst_amount
        numeric igst_amount
        numeric grand_total
    }
    invoice_lines {
        uuid id PK
        uuid invoice_id FK
        uuid item_id FK
        numeric qty
        numeric unit_price
        numeric taxable_amount
        numeric gst_rate
        numeric cgst_amount
        numeric sgst_amount
        numeric igst_amount
        numeric line_total
        string batch_code
    }
    credit_notes {
        uuid id PK
        uuid invoice_id FK
        uuid created_by FK
        string credit_note_number UK
        date credit_date
        boolean restock_items
        numeric total_credit_amount
    }
    payments {
        uuid id PK
        uuid invoice_id FK
        uuid created_by FK
        date payment_date
        numeric amount
        string mode
        string reference_no
    }
    dispatches {
        uuid id PK
        uuid invoice_id FK
        uuid created_by FK
        date dispatch_date
        string vehicle_number
        string driver_name
    }
    dispatch_lines {
        uuid id PK
        uuid dispatch_id FK
        uuid invoice_line_id FK
        uuid item_id FK
        numeric qty_dispatched_base
    }
    batch_dispatch_allocations {
        uuid id PK
        uuid dispatch_line_id FK
        uuid fifo_cost_layer_id FK
        string batch_code
        numeric qty_allocated_base
        numeric unit_cost_base
    }
    audit_logs {
        uuid id PK
        uuid user_id FK
        string action
        string entity_type
        string entity_id
        jsonb before_data
        jsonb after_data
    }
    idempotency_keys {
        uuid id PK
        string client_uuid UK
        string endpoint
        string request_hash
        int response_status
        uuid created_by FK
    }

    items ||--o{ product_variants : "has pack size"
    boms ||--o{ product_variants : "shared recipe"
    boms ||--o{ bom_versions : "versioned recipes"
    bom_versions ||--o{ bom_lines : "raw ingredients"
    bom_versions ||--o{ packaging_bom_lines : "packaging rules"
    items ||--o{ bom_lines : "ingredient"
    items ||--o{ packaging_bom_lines : "pouch or carton"
    suppliers ||--o{ purchases : "supplies"
    purchases ||--o{ purchase_lines : "contains"
    items ||--o{ purchase_lines : "purchased"
    bom_versions ||--o{ production_runs : "governs"
    product_variants ||--o{ production_runs : "produces"
    production_runs ||--o{ production_consumptions : "consumes"
    production_runs ||--o{ production_variances : "measures"
    items ||--o{ stock_ledger : "tracks movements"
    items ||--o{ fifo_cost_layers : "costs batches"
    fifo_cost_layers ||--o{ fifo_layer_consumptions : "depletes"
    items ||--o{ stock_adjustments : "adjusts"
    customers ||--o{ sales_orders : "places"
    sales_orders ||--o{ sales_order_lines : "requests"
    sales_orders ||--o{ invoices : "billed by"
    customers ||--o{ invoices : "billed to"
    invoices ||--o{ invoice_lines : "details"
    invoices ||--o{ credit_notes : "reverses"
    invoices ||--o{ payments : "receives"
    invoices ||--o{ dispatches : "ships"
    dispatches ||--o{ dispatch_lines : "delivers"
    dispatch_lines ||--o{ batch_dispatch_allocations : "allocates FEFO"
    fifo_cost_layers ||--o{ batch_dispatch_allocations : "traces batch"
    users ||--o{ audit_logs : "performs"
```

---

## 2. Mapping of 25 Required Business Entities

| # | Business Entity (Phase 3) | Implemented SQLAlchemy Model(s) / Table(s) |
|---|---|---|
| 1 | Users and roles | `User`, `UserRole` (`users`) |
| 2 | Customers | `Customer`, `CustomerType` (`customers`) |
| 3 | Products | `Item` (`items` with `ItemType.FINISHED_GOOD`) |
| 4 | Product pack sizes | `ProductVariant` (`product_variants`: `pack_weight_g`, `packets_per_carton`, `selling_price`) |
| 5 | Raw materials | `Item` (`items` with `ItemType.RAW_MATERIAL`) |
| 6 | Packaging materials | `Item` (`items` with `ItemType.PACKAGING`) |
| 7 | Units of measurement | `Item.base_unit`, `Item.display_unit`, `Item.conversion_factor` (`kg->g=1000`, `L->ml=1000`, `pcs->pcs=1`, `pkt->pkt=1`) |
| 8 | Suppliers | `Supplier` (`suppliers`) |
| 9 | Purchases | `Purchase`, `PurchaseStatus` (`purchases`) |
| 10 | Purchase items | `PurchaseLine` (`purchase_lines`) |
| 11 | Bill of Materials | `Bom`, `BomVersion` (`boms`, `bom_versions`) |
| 12 | BOM material lines | `BomLine`, `PackagingBomLine` (`bom_lines`, `packaging_bom_lines`) |
| 13 | Production runs | `ProductionRun`, `ProductionRunStatus` (`production_runs`) |
| 14 | Production material consumption | `ProductionConsumption` (`production_consumptions`) |
| 15 | Production output and wastage | `ProductionRun` (`good_output_packets`, `damaged_pouches`, `cartons_used`, `scrap_qty_base`), `ProductionVariance` (`production_variances`) |
| 16 | Sales orders | `SalesOrder`, `SalesOrderStatus` (`sales_orders`) |
| 17 | Sales order items | `SalesOrderLine` (`sales_order_lines`) |
| 18 | GST invoices | `Invoice`, `InvoiceStatus`, `CreditNote` (`invoices`, `credit_notes`) |
| 19 | Invoice items | `InvoiceLine` (`invoice_lines`) |
| 20 | Dispatch records | `Dispatch`, `DispatchLine`, `BatchDispatchAllocation` (`dispatches`, `dispatch_lines`, `batch_dispatch_allocations`) |
| 21 | Customer payments | `Payment`, `PaymentMode` (`payments`) |
| 22 | Stock ledger | `StockLedger`, `FifoCostLayer`, `FifoLayerConsumption`, `StockAdjustment` (`stock_ledger`, `fifo_cost_layers`, `fifo_layer_consumptions`, `stock_adjustments`) |
| 23 | Costing records | `ProductionRun` costing columns + `FifoCostLayer` / `FifoLayerConsumption` |
| 24 | Overhead records | `ProductionRun.labour_cost`, `ProductionRun.overhead_cost` (power, gas, factory utilities) |
| 25 | Audit logs | `AuditLog`, `IdempotencyKey` (`audit_logs`, `idempotency_keys`) |

---

## 3. Enforced Financial & Inventory Invariants

- **Strict Decimal Arithmetic:**
  - Monetary columns (`taxable_amount`, `cgst_amount`, `sgst_amount`, `igst_amount`, `grand_total`, `amount`, `labour_cost`, `overhead_cost`): `NUMERIC(14, 2)`
  - Quantity & scaling columns (`qty_delta_base`, `qty_per_batch`, `conversion_factor`): `NUMERIC(14, 4)`
  - Cost-per-base-unit columns (`unit_cost_base`): `NUMERIC(18, 6)`
  - Percentages (`gst_rate`, `variance_pct`, `variance_threshold_pct`): `NUMERIC(9, 4)`
- **Ledger-Only Stock Balance:** `items` intentionally has NO `current_stock` column. Live stock = `SUM(stock_ledger.qty_delta_base)` reconciled against `SUM(fifo_cost_layers.remaining_qty_base)`.
- **PostgreSQL Immutability Triggers:** `trg_stock_ledger_immutable`, `trg_audit_logs_immutable`, `trg_invoices_no_delete`, `trg_invoices_immutable_fields`, `trg_invoice_lines_immutable`, `trg_fifo_layer_consumptions_immutable`.
- **Referential Integrity:** Every foreign key uses `ON DELETE RESTRICT`.
- **Retry Safety:** `idempotency_keys` stores `client_uuid` + SHA-256 `request_hash` so retried syncs replay without creating duplicate ledger rows and reject mutated payloads with `409 Conflict`.
