# FactoryFlow ERP — Order-to-Audit Manufacturing System

Full-stack **Order-to-Audit ERP** built for the **Centre for Digital Infrastructure, NIT Tiruchirappalli** problem statement (`problem_statement.txt`), covering raw-material inward purchases, FIFO/FEFO batch inventory accounting, weight-scaled recipes (BOMs), variance & wastage auditing, GST tax invoicing (intra-state `CGST+SGST` and inter-state `IGST`), customer receivables, and 18 exportable statutory reports.

---

## Architecture & Tech Stack

- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS (`frontend/`)
- **Backend:** FastAPI, SQLAlchemy 2.x, Pydantic v2, Alembic, ReportLab PDF, OpenPyXL (`backend/`)
- **Database:** Supabase PostgreSQL (production) / SQLite (`factoryflow_dev.db` local development fallback)
- **Authentication:** Firebase Authentication (`RS256`) + Backend Role Mapping / Local Evaluation JWT (`HS256`)

Detailed documentation:
- [Repair Audit](REPAIR_AUDIT.md) — Module-by-module audit & resolved defects
- [Firebase Setup Guide](docs/FIREBASE_SETUP.md) — Firebase Console setup & auth flow
- [Demo Execution Guide](docs/DEMO_EXECUTION.md) — Step-by-step Section 5 evaluator walkthrough
- [Known Limitations](docs/KNOWN_LIMITATIONS.md) — Honest limitations & environment notes
- [System Design Note](docs/DESIGN_NOTE.md) — Architecture, Stock Equation, Costing Reconciliation (`₹30.90` FIFO vs `₹31.14` Weighted Avg)
- [Data Model](docs/DATA_MODEL.md) — ER Diagram & 29-table schema mapping
- [Requirements Traceability](docs/REQUIREMENTS_TRACEABILITY.md) — Sections 1–10 coverage matrix
- [Initial Audit](docs/INITIAL_AUDIT.md) — Root-cause remediation log
- [Deployment Guide](DEPLOYMENT.md) — Vercel (Frontend), Render (Backend), Supabase (PostgreSQL)

---

## User Roles (RBAC)

| Role | Default Username | Default Password (Dev) | Access & Responsibilities |
|---|---|---|---|
| `SALESMAN` | `salesman` | `FactoryFlow@123` | Mobile-first order capture, offline outbox queue, live GST preview, shortage visibility, scoped Customer-Wise Sales report. |
| `ADMIN` | `admin` | `FactoryFlow@123` | Master data/BOMs/users, edit/approve/reject/partial-fulfill orders, GST invoice PDFs, FEFO dispatch, payment receipts, credit notes, batch traceability. |
| `PRODUCTION` | `production` | `FactoryFlow@123` | Inward purchases, dynamic scaled-BOM runs (1-step & 2-step), overhead updates, variance/wastage logging, stock adjustments. |
| `AUDITOR` | `auditor` | `FactoryFlow@123` | Strictly read-only access across all 18 statutory monthly reports with date filters and `.CSV` / `.XLSX` / `.PDF` exports (all mutations blocked `403`). |
| `OWNER` | `owner` | `FactoryFlow@123` | Executive dashboard (Today's Orders, Receivables, Low-Stock & Shortage Alerts, BOM Variances, per-SKU Stock Balances, Batch Profitability) + full visibility. |

> **Security:** Set `ENVIRONMENT=production` (backend) and `VITE_ENABLE_DEMO=false` (frontend) to disable evaluator 1-click role switching in live production environments.

---

## Quick Local Setup

### 1. Environment Configuration
- Copy `.env.example` to `backend/.env` (set `DATABASE_URL`, `SECRET_KEY`, and optionally `FIREBASE_PROJECT_ID` / `FIREBASE_SERVICE_ACCOUNT_JSON`).
- Copy `frontend/.env.example` to `frontend/.env` (set `VITE_FIREBASE_*` keys and `VITE_API_BASE_URL=/api`).

### 2. Backend Setup & Benchmark Seed
```powershell
cd e:\FactoryFlow\backend
pip install -r requirements.txt

# Seed demo operator accounts & reset/seed Section 5 initial state
python scripts/seed_benchmark.py --reset

# Verify complete NIT Trichy Section 5 Benchmark (18/18 checks)
python scripts/seed_benchmark.py --verify

# Start FastAPI backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 3. Frontend Setup & Build
```powershell
cd e:\FactoryFlow\frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```
Build for production check:
```powershell
npm run build
```

---

## Automated Verification

```powershell
# Backend test suite
cd e:\FactoryFlow\backend
pytest -v

# Standalone Section 5 end-to-end check
python scripts/seed_benchmark.py --verify
```

All 18 NIT Trichy Section 5 checks (Flour `120 kg`, Oil `19.5 L`, Spice `3.8 kg`, Pouches `306`, Cartons `21`, Yield `-6%`, Oil `+5%`, FG `238 -> 88 pkts`, Retailer A `₹7,500 + ₹187.50 CGST + ₹187.50 SGST = ₹7,875.00`, Outstanding `₹3,875.00`, Distributor B `32 pkts` deficit & KA IGST, FIFO cost `₹30.90/pkt`) are verified automatically by `scripts/seed_benchmark.py --verify` and `tests/test_phase9_12_e2e.py`.
