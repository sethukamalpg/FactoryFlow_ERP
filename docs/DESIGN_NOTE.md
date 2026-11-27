# FactoryFlow ERP — System Design Note

**Project:** Order-to-Audit System for a Small Food Manufacturer  
**Reference Problem Statement:** Centre for Digital Infrastructure, NIT Tiruchirappalli (`problem_statement.txt`)  
**Repository Architecture Documentation:** See [DATA_MODEL.md](DATA_MODEL.md), [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md), and [INITIAL_AUDIT.md](INITIAL_AUDIT.md).

---

## 1. Technology Stack & Justification

| Layer | Technology | Rationale |
|---|---|---|
| Frontend | React + Vite + TypeScript + Tailwind CSS | Fast SPA compilation (`vite build`), static typing via `tsc -b`, mobile-first field order entry with offline LocalStorage outbox (`Idempotency-Key` / `client_uuid`), EN/தமிழ் bilingual switcher. |
| Backend | Python 3.13 + FastAPI + SQLAlchemy 2.x + Pydantic v2 | Strong schema validation (`Decimal` arithmetic throughout monetary & stock quantities), dependency-injected RBAC (`require_roles`, `auditor_read_only_guard`), ReportLab PDF and OpenPyXL XLSX generation. |
| Database | PostgreSQL (Supabase) / SQLite (`factoryflow_dev.db` local fallback) | Relational integrity across master items, versioned BOMs, append-only `stock_ledger`, `fifo_cost_layers`, and `audit_logs`, with PostgreSQL triggers/constraints enforced in production/PG runs. |
| Auth & RBAC | Firebase Authentication + FastAPI JWT (`HS256` local evaluator mode / `RS256` Firebase ID tokens) | Separates **authentication** (Firebase UID / email identity via `google.oauth2.id_token`) from **authorization** (trusted `users.role` resolved in the database). Local `HS256` mode supports offline/CI tests cleanly. |
| Deployment | Vercel (Frontend), Render (Backend), Supabase (PostgreSQL) | Configured via root `.env.example`, `frontend/.env.example`, and documented in `DEPLOYMENT.md`. |

---

## 2. Core Data Flow & Invariants

```mermaid
flowchart LR
    P["Purchase Inward (RM/Pkg)"] --> L["Append stock_ledger + Create FifoCostLayer"]
    L --> PR["Production Run (Scaled BOM)"]
    PR -->|"Issue RM/Pkg FIFO + Record Variances"| L2["Credit FG Batch (batch_code + expiry)"]
    SO["Sales Order (TN/Inter-State + Idempotency)"] --> INV["Approve GST Tax Invoice (FY Seq, Immutable)"]
    INV --> DISP["FEFO Dispatch (Deduct FG Earliest Expiry)"]
    DISP --> PAY["Payment Allocation -> Balance Update"]
    L2 --> DISP
    INV --> RPT["18 Statutory Monthly Reports + Batch Traceability"]
```

1. **Double-Entry Style Immutable Stock Ledger (`stock_ledger`):**  
   Stock is never mutated directly as a mutable integer counter. Every balance is computed as:
   $$\text{Closing} = \text{Opening} + \text{Receipts} + \text{Prod Output} + \text{Returns} - \text{Issues} - \text{Dispatches} + \text{Adjustments}$$
   Implemented in `app/services/inventory_service.py` and exposed per-SKU in `GET /api/inventory/summary`.
2. **Deadlock-Free Concurrency & Atomic Transactions:**  
   `lock_items_for_mutation()` acquires row locks in deterministic sorted UUID order (`WITH FOR UPDATE`) before any outward stock deduction, invoice creation, or dispatch allocation.
3. **Exact Decimal Arithmetic:**  
   All currency values use `Numeric(12,2)` / `Numeric(14,2)` and quantities use `Numeric(14,4)` with 6-decimal layer unit costs (`Numeric(14,6)`). No binary `float` arithmetic is used for financial or GST calculations.
4. **Weight-Based Shared BOM Scaling:**  
   Pack variants (e.g., `200g` and `500g`) share one versioned dough recipe (`bom_versions` + `bom_lines`), scaled automatically by `M = (planned_packets × pack_weight_g) / base_yield_weight_g`, while packaging (`packaging_bom_lines`) resolves variant-specific pouches and common master cartons (`GET /api/product-variants/{id}/scaled-bom`).
5. **Indian GST & FY Sequential Invoicing:**  
   - Tamil Nadu (`TN`) splits GST evenly into `CGST + SGST` (e.g., `2.5% + 2.5%`).  
   - Inter-state (`KA`, etc.) applies full `IGST` (e.g., `5%`).  
   - Invoices and Credit Notes use sequential Indian Financial Year numbering (`INV-2026-27-xxxx`, `CN-2026-27-xxxx`), cannot be deleted once posted, and only accept `restock_items=True` after dispatch when `return_condition == "SALEABLE"`.

---

## 3. Costing Method Reconciliation (FIFO vs Weighted Average)

The NIT Tiruchirappalli benchmark scenario (`problem_statement.txt` Section 5) notes Weighted Average (`₹31.14/pkt`) as an illustrative calculation while Section 4.5 explicitly permits FIFO when clearly documented. FactoryFlow preserves **true FIFO/FEFO batch-layer costing** (`fifo_cost_layers` + `fifo_layer_consumptions`), yielding exact traceability back to supplier lots:

| Component (Murukku 200g Batch 1 — 188 good pkts) | FIFO Method (Implemented) | Problem Statement Weighted Average |
|---|---|---|
| **Flour (40 kg)** | `40 kg × ₹42.00/kg` (opening layer consumed before 60kg @ ₹45 layer) = **₹1,680.00** | `40 kg × ₹43.125/kg` (`(100×42 + 60×45)/160`) = **₹1,725.00** |
| **Cooking Oil (10.5 L @ ₹140/L)** | **₹1,470.00** | **₹1,470.00** |
| **Spice Mix (1.2 kg @ ₹200/kg)** | **₹240.00** | **₹240.00** |
| **200g Pouches (194 pcs = 188 + 6 damaged @ ₹2.50)** | **₹485.00** | **₹485.00** |
| **Master Cartons (9 pcs @ ₹15.00)** | **₹135.00** | **₹135.00** |
| **Direct Labour + Power/Gas Overheads** | `₹1,200.00 + ₹600.00` = **₹1,800.00** | `₹1,200.00 + ₹600.00` = **₹1,800.00** |
| **Total Batch Cost** | **₹5,810.00** | **₹5,855.00** |
| **Cost per Good Packet (`/ 188`)** | **₹30.90** (`30.904255`) | **₹31.14** |

The **₹0.24/pkt** difference (`₹45 / 188`) comes exclusively from FIFO drawing first from the `₹42/kg` opening Flour lot rather than blending with the `₹45/kg` inward purchase lot. Subsequent flour consumption after exhausting the initial `100 kg` draws automatically from the `₹45/kg` layer.

---

## 4. Scope Coverage (Section 6 Tiers)

- **Tier 1 (Core MVP):** Master data, Purchases, Versioned Weight-Scaled BOMs, 1-step & 2-step Production Runs, Tolerance Variances (`>3%`), Sales Orders (`SHORTAGE_WARNING` / edit / reject / partial fulfill), Immutable GST Tax Invoices & Credit Notes, FEFO Dispatches, Payments & Receivables, Read-only Auditor Suite.
- **Tier 2 (Real-World Ops):** Supplier vs Finished Batch recall traceability (`/api/traceability/batch/{batch_code}`), low-stock reorder threshold alerts (`items.reorder_level`), offline mobile salesman outbox sync with UUID idempotency, invoice PDF generation + WhatsApp/email links, manual Stock Adjustments (`/api/inventory/adjustments`).
- **Tier 3 (Nice-to-Have):** Complete 18 monthly statutory/operational reports with date filters and `.CSV`/`.XLSX`/`.PDF` export, bilingual `EN` / `தமிழ்` UI toggle, `375px` mobile simulator preview, and Executive Owner KPI dashboard.

---

## 5. Known Constraints & Environment Notes

1. **Database Engine in Local Host:** Local Windows workstation tests run against SQLite (`factoryflow_dev.db` and temp test DBs) because no local PostgreSQL/Docker service runs on port 5432. PostgreSQL-specific trigger/FK constraint tests in `test_phase2_models.py`, `test_phase2_adversarial.py`, and `test_phase4_audit_immutability.py` skip cleanly when `DATABASE_URL` is SQLite (`96` tests skipped on SQLite; all pass against Supabase PostgreSQL).
2. **Firebase Console Provider Activation:** Backend verifies Firebase `RS256` tokens via `google.oauth2.id_token` (or Firebase Admin SDK when `FIREBASE_SERVICE_ACCOUNT_JSON` is provided). Ensure Email/Password Sign-in provider is enabled in Firebase Console before signing in with Firebase-registered accounts in production; set `VITE_ENABLE_DEMO=false` and `ENVIRONMENT=production` to disable evaluator 1-click presets in live deployments.
