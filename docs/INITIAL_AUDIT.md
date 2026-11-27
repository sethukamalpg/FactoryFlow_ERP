# FactoryFlow ERP — Initial Repository Audit

**Audit Date:** 2026-11-25  
**Scope:** Complete inspection of `frontend/`, `backend/`, `alembic/`, `scripts/`, `tests/`, `.env` structure, and live runtime behavior against `problem_statement.txt`.

---

## 1. Critical Runtime, Build & Performance Bugs Identified

1. **12.45-Second Latency Per Authenticated Request (`backend/app/core/firebase.py`, `backend/app/dependencies/auth.py`)**
   - **Root Cause:** `get_current_user` unconditionally invoked `verify_firebase_id_token(token)` *before* checking the JWT algorithm header (`HS256` internal JWT vs `RS256` Firebase token). When `FIREBASE_PROJECT_ID` is set without `FIREBASE_SERVICE_ACCOUNT_JSON`, `firebase_admin.auth.verify_id_token()` initializes `ApplicationDefault` credentials and pings the GCP Compute Metadata endpoint (`169.254.169.254`) three times with 3s timeouts (`cProfile` measured **11.911s** inside `google.auth.compute_engine._metadata.is_on_gce`).
   - **Impact:** Every authenticated API call in local dev/testing/pytest using internal HS256 tokens stalled ~12.45 seconds, timing out UI role switches and causing full pytest runs to exceed 10 minutes.
   - **Fix:** Inspect `jwt.get_unverified_header(token)` first (skip Firebase completely for `HS256` tokens), and use `google.oauth2.id_token.verify_firebase_token` with cached requests session when only `FIREBASE_PROJECT_ID` is configured (falling back cleanly to Firebase Admin SDK when `FIREBASE_SERVICE_ACCOUNT_JSON` is provided).

2. **Frontend TypeScript Production Build Fails (`frontend/src/components/ErrorBoundary.tsx`)**
   - **Root Cause:** `npm run build` runs `tsc -b && vite build`. `tsconfig.app.json` enforces `noUnusedLocals` and `verbatimModuleSyntax`, but `ErrorBoundary.tsx` imports `React, { Component, ErrorInfo, ReactNode }` (`React` unused -> TS6133; `ErrorInfo` and `ReactNode` must use `import type` -> TS1484).
   - **Impact:** Vercel production build would fail completely until repaired.

3. **5× Duplicate Route Registration (`backend/app/api/customers.py`)**
   - **Root Cause:** `@router.get("/{id}/receivables", ...)` and duplicate imports appear five times inside `customers.py` (lines 72, 89, 165, 231, 279).
   - **Impact:** OpenAPI schema duplication and code smell.

4. **Owner Dashboard Mixes Incompatible Units (`backend/app/api/reports.py` lines 216–223)**
   - **Root Cause:** `stock_totals` sums raw `StockLedger.qty_delta_base` grouped only by `ItemType` (`RAW_MATERIAL` sums grams of flour + millilitres of oil + grams of spice into a meaningless scalar `143300.0`). Also `orders_count` counts all historical orders rather than distinguishing today's orders from total orders.
   - **Impact:** Violates unit-safety rules ("never mix g, ml, pcs").

5. **Purchase Register Report Column Mislabeling (`backend/app/api/reports.py` line 139)**
   - **Root Cause:** `purchase-register` maps `"taxable": float(pl.line_total)`, even though `PurchaseLine.line_total` in `purchase_service.py` includes input GST (`taxable_value + cgst + sgst + igst`).

6. **Authentication State & Token Lifecycle Gaps (`frontend/src/App.tsx`, `frontend/src/context/AuthContext.tsx`, `backend/app/api/benchmark.py`)**
   - **Root Cause:**
     - `AuthContext.tsx` is implemented but unused by `main.tsx`/`App.tsx`.
     - `App.tsx` decodes JWT role client-side via `atob(token.split(".")[1])` on startup (`?? "OWNER"`!), which breaks on Firebase ID tokens (which don't carry ERP `role` claims) and trusts client-decoded tokens rather than `GET /api/auth/me`.
     - `App.tsx` sign-out removes `ff_token` from `localStorage` without calling Firebase `signOut()` or `/api/auth/logout`.
     - `POST /api/demo/switch-role/{role}` and `/demo/reset-section5` have no production environment guard — if exposed with `ENVIRONMENT=production`, anyone could mint an ADMIN token.

7. **Salesman Invoice Scoping & PDF Download Bugs (`backend/app/api/invoices.py`)**
   - **Root Cause:** `GET /api/invoices` returns all invoices to `SALESMAN` (not scoped to orders created by that salesman), while `GET /api/invoices/{id}/pdf` checks `invoice_resp.created_by != current_user.id` (which is the Admin who posted the invoice, blocking the Salesman from downloading their own customer's invoice PDF).

8. **ReportLab Helvetica `₹` Glyph Rendering Issue (`backend/app/services/sales_service.py`)**
   - **Root Cause:** Standard `Helvetica` Type1 WinAnsi encoding lacks Unicode U+20B9 (`₹`), causing PDF viewers to render fallback boxes instead of Rupee labels unless ASCII `"Rs."` / `"INR"` or an embedded TrueType font is used.

9. **Offline Outbox Infinite Retry Risk & Hardcoded GST Rate (`frontend/src/views/SalesmanView.tsx`)**
   - **Root Cause:** `useEffect(..., [isOffline, outbox])` resets `outbox` to a new array instance `remaining` even when zero items synced, re-triggering the effect continuously on failure. Preview GST rate is hardcoded at `0.05` instead of `vari?.item?.gst_rate`. Orders table displays `Available in Stock` / `Shortage Warning` rather than full workflow status (`SUBMITTED`, `INVOICED`, `DISPATCHED`, `CANCELLED`).

10. **Production UI Hardcoding & Missing Overhead Patch (`frontend/src/views/ProductionView.tsx`)**
    - **Root Cause:** Hardcodes 3 raw material inputs (`RM-FLOUR`, `RM-OIL`, `RM-SPICE`) instead of dynamically loading `/api/product-variants/{id}/scaled-bom`, hardcodes `"Target: ₹30.90"` in the batch card (line 498), hardcodes Purchase SKU options, and lacks UI for `PATCH /api/production-runs/{id}/costs` or two-step start/complete runs.

11. **Admin UI Stale Action Buttons & Missing Order Controls (`frontend/src/views/AdminAuditorOwnerViews.tsx`)**
    - **Root Cause:** Shows `FEFO Dispatch` form even when `inv.is_dispatched` is already true (triggering 409 on click), shows `Issue Credit Note` on already `CANCELLED_BY_CN` invoices, lacks order qty/price editing (`PATCH /api/orders/{id}`), order rejection (`POST /api/orders/{id}/reject`), partial fulfillment, and share links (WhatsApp/Email).

12. **PostgreSQL vs SQLite Test Environment & Missing Phase 8–12 Test Coverage**
    - **Root Cause:** Local `.env` / `backend/.env` point to SQLite (`factoryflow_dev.db`), and no PostgreSQL server is running locally (`localhost:5432` closed, `docker`/`psql` not available). Consequently, PostgreSQL trigger/schema tests (`test_phase2_models.py`, `test_phase2_adversarial.py`, 6 trigger tests in `test_phase4_audit_immutability.py`) are skipped. Furthermore, `test_phase8_production.py` only contains 1 RBAC test, and Phases 9–12 + Section 5 E2E have zero pytest tests.

---

## 2. Missing Feature Summary vs Problem Statement

- **Reports (§4.6):** Only 6 of 17 required reports exist, and `AuditorView` has no date-range filter controls (`start_date`, `end_date`).
- **Inventory (§4.4):** `StockAdjustment` table exists in SQLAlchemy/SQL without any service/API endpoints; `reorder_level` is not modelled (`< 10` hardcoded in UI); stock equation (`opening + in - out ± adj = closing`) summary endpoint is missing.
- **Invoice Numbering (§4.2):** Uses calendar year `INV-YYYY-xxxx` instead of Indian Financial Year `INV-YYYY-YY-xxxx` (Apr–Mar).
- **Seed Script (§5, §7):** `backend/scripts/seed_benchmark.py` requested in Phase 6 is missing (only `scripts/seed_demo_users.py` exists).
- **Costing Method Documentation (§4.5, §5, §8):** Codebase implements exact **FIFO/FEFO** (`₹30.90/pkt` for Section 5 Murukku run), whereas the prompt gives an illustrative weighted-average figure (`₹31.14/pkt`). Must reconcile both explicitly in `README.md` and `docs/DESIGN_NOTE.md`.
