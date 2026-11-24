# FactoryFlow ERP

FactoryFlow is a role-based order-to-audit ERP for a small packaged-snack manufacturer. It connects field sales, customer verification, GST invoices, dispatch, payments, purchasing, BOM-based production, ledger stock, costing and audit reports.

## Stack

- React, TypeScript and Vite frontend
- FastAPI, SQLAlchemy and Pydantic backend
- PostgreSQL for production; SQLite is supported for local evaluation
- Docker Compose for local infrastructure
- Argon2 password hashing and JWT authentication
- ReportLab and OpenPyXL for PDF/XLSX exports

React provides a responsive PWA-ready interface. FastAPI provides typed APIs and transactional business rules. SQLAlchemy uses an append-only stock ledger instead of manually overwritten stock balances.

## Run locally

```powershell
docker compose up -d postgres

cd backend
python -m pip install -r requirements.txt
alembic upgrade head
python -m uvicorn app.main:app --reload --port 8000

cd ..\frontend
npm install
npm run dev
```

Open `http://localhost:5173`. API documentation is at `http://localhost:8000/docs`.

## Initial operator accounts

Run the operator/master-data seeder:

```powershell
python scripts\seed_demo_users.py
```

The seeder creates these role accounts:

| Username | Role |
|---|---|
| salesman | Salesman |
| admin | Factory admin |
| production | Production supervisor |
| auditor | Accountant/auditor |
| owner | Owner |

All seeded accounts use `FactoryFlow@123`. Change it after deployment. This is an initial administrator-created account setup, not an anonymous role switch or demo login.

## Main workflows

- Salesman: select a customer and variant, enter quantity, submit an order, track status and customer sales.
- Admin: review availability, approve or reject orders, generate invoices, enter dispatch details, record payments and issue credit notes.
- Production: record purchases, production runs, actual output and wastage.
- Auditor: view read-only statutory registers and export CSV, XLSX or PDF reports.
- Owner: view order, stock, receivable and variance KPIs.

## Stock and costing

Stock is never stored as an editable current balance. Balances are derived from `stock_ledger` entries linked to source transactions. Purchases create FIFO cost layers. Production consumes raw materials and packaging according to actual quantities and adds good finished output. Dispatch consumes stock using FEPO/FEFO-compatible batch allocation where available. The valuation method is FIFO.

Labour and overhead are allocated to the run and divided by good output packets, giving the finished-good unit cost:

`cost per packet = (raw material and packaging FIFO cost + labour + overhead) / good packets`

## GST assumptions

- Tamil Nadu transactions use 2.5% CGST + 2.5% SGST.
- Other states use 5% IGST.
- Invoice numbers are sequential and financial-year aware.
- Posted invoices are immutable and cancelled by credit note.

## Benchmark scenario

The seeded scenario contains the flour, oil, spice, pouch, carton and Murukku master data described in the problem statement. One batch can be recorded with 40 kg flour, 10.5 litres oil, 1.2 kg spice, 188 good packets, 6 damaged pouches and 9 cartons.

## Reports

- Sales register
- GST summary
- Purchase register
- Stock ledger
- Production variances
- Customer receivables with ageing

Reports support JSON preview and CSV/XLSX/PDF download, with date-range parameters where applicable.

## Known deployment notes

- Configure `DATABASE_URL`, `SECRET_KEY` and `CORS_ORIGINS` before production.
- Use HTTPS and rotate the initial seeded passwords.
- Offline sales require browser reconnection and preserve the idempotent local outbox.
