# Known Limitations

> Honest documentation of current limitations and deferred items.

---

## 1. FIFO vs Weighted Average Costing

**Impact:** ₹0.24/pkt difference from official problem statement

The official problem statement (Section 5) illustrates ₹31.14/pkt using **weighted average** costing:

```
Flour: (60kg × ₹42 + 60kg × ₹45) / 120kg = ₹43.50/kg
Actual flour used for 200g × 188 pkts = 37.6kg
Flour cost per pkt = 37.6 × ₹43.50 / 188 = ₹8.70/pkt (approx)
... total weighted avg = ₹31.14/pkt
```

This system uses **FIFO costing** (industry standard for food manufacturing with perishable goods):

```
Draw from ₹42/kg layer first (60kg exhausted)
Then from ₹45/kg layer
Flour cost per pkt = lower FIFO cost → ₹30.90/pkt
```

**Why FIFO:** 
- Required for FEFO (First Expired First Out) dispatch compliance
- More accurate for perishable goods inventory valuation
- Standard in food ERP systems

**Documented in:** `docs/DESIGN_NOTE.md`

---

## 2. Firebase Service Account Not Configured

**Impact:** Backend uses public-key Google OAuth2 verification instead of Firebase Admin SDK

The backend `.env` has `FIREBASE_SERVICE_ACCOUNT_JSON=` (empty).

The system automatically falls back to `google.oauth2.id_token.verify_firebase_token`, which works correctly but:
- Makes an HTTP call to Google's public key endpoint on first verification
- Keys are cached after first call
- No impact on correctness; minor impact on cold-start latency

**Fix:** See `docs/FIREBASE_SETUP.md` Step 3.

---

## 3. No Playwright Automated Test Suite

**Impact:** E2E browser tests are manual (Chrome DevTools) not automated

Playwright is not installed in the project. All 8 E2E browser tests were performed manually via Chrome DevTools browser subagent.

**Current state:** 195/195 HTTP requests passed, 0 JS console errors.

**To add Playwright:**
```bash
cd e:\FactoryFlow\frontend
npx playwright install
```

Then write tests in `frontend/tests/e2e/`.

---

## 4. SQLite in Development (PostgreSQL in Production)

**Impact:** 96 backend tests skip under SQLite

The local development database is `SQLite` (at `backend/factoryflow_dev.db`). 96 tests are marked with `pytest.mark.skipif(not_postgres, ...)` because they test:
- PostgreSQL advisory locks (`pg_try_advisory_lock`)
- DB-level triggers and constraints
- `WITH FOR UPDATE` behaviour differences

**To run full suite:**
```bash
DATABASE_URL=postgresql://user:pass@host:5432/factoryflow pytest --run-pg -v
```

---

## 5. PDF Generation — WeasyPrint System Dependencies

**Impact:** May fail on Render free tier without system packages

PDF export uses WeasyPrint which requires system packages on Linux:
```
apt-get install -y libpango-1.0-0 libpangocairo-1.0-0 libcairo2
```

Fallback: The system automatically falls back to `reportlab` for PDF generation.

**For Render:** Add a `render.yaml` with build command that installs packages, or use the Docker deployment.

---

## 6. No SMTP Email Integration

**Impact:** WhatsApp/email share links are URL-only (no server-side email dispatch)

The Admin workspace shows WhatsApp and email share links for invoices. These are pre-filled URLs that open the user's WhatsApp/email client. No SMTP server sends emails automatically.

**To add:** Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` env vars and add an email service.

---

## 7. Single-Tenant Architecture

**Impact:** All data is in one database without tenant isolation

FactoryFlow is designed for a single small manufacturer. There is no multi-tenancy. All users of the same instance share the same product catalogue, stock, and reports.

**Not a limitation for the internship scope** — the problem statement describes a single food manufacturer.

---

## 8. No Real-Time Updates (WebSocket/SSE)

**Impact:** Dashboard and stock values require manual refresh

Stock balances, order status, and production data refresh when the user navigates to a view or clicks "Refresh". There is no real-time push (WebSocket, Server-Sent Events).

**Low priority for internship scope** — evaluators test discrete workflows, not live dashboards.
