# FactoryFlow ERP

**Production-Grade Order-to-Audit ERP for South Indian Snack Manufacturing**

> NIT Tiruchirappalli — Centre for Digital Infrastructure (CDI) Winter Internship Technical Evaluation

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2.0, Pydantic v2, Alembic |
| Auth | Argon2 (password hashing) + JWT (bearer tokens) |
| Database | PostgreSQL 16 (Docker local / Supabase Session Pooler prod) |
| Frontend | React + TypeScript + Vite, Tailwind CSS + shadcn/ui |
| Reports | ReportLab (PDF), OpenPyXL (Excel) |
| CI/CD | GitHub Actions → Vercel (FE) + Render (BE) + Supabase (DB) |

## Quick Start (Local Development)

### Prerequisites
- Python 3.11+
- Node.js 20+
- Docker & Docker Compose (for PostgreSQL)

### 1. Start PostgreSQL
```bash
docker compose up -d postgres
```

### 2. Backend
```bash
cd backend
cp ../.env.example .env
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend
```bash
cd frontend
npm install
npm run dev
```

### 4. Verify
- API Docs: http://localhost:8000/docs
- Health Check: http://localhost:8000/api/health
- Frontend: http://localhost:5173

## Project Structure

```
FactoryFlow/
├── backend/           # FastAPI + SQLAlchemy + Alembic
│   ├── app/
│   │   ├── api/       # Route handlers
│   │   ├── core/      # Config, DB, security
│   │   ├── db/        # Base model
│   │   ├── models/    # SQLAlchemy ORM models
│   │   ├── schemas/   # Pydantic request/response schemas
│   │   ├── services/  # Business logic (ledger, FIFO, BOM, GST)
│   │   └── repositories/  # Data access layer
│   ├── tests/         # Pytest suite
│   └── alembic/       # Database migrations
├── frontend/          # React + TypeScript + Vite
├── docs/              # Architecture documents
├── scripts/           # Utility scripts
└── .github/workflows/ # CI pipeline
```

## Architectural Rules

1. **ZERO FLOATS** — `Decimal(ROUND_HALF_UP)` + `NUMERIC(14,2/4)` everywhere
2. **LEDGER-ONLY STOCK** — Append-only `stock_ledger`, no mutable `current_stock`
3. **TRUE FIFO + FEFO** — Separate cost layers with `SELECT FOR UPDATE` locking
4. **FIVE ROLES (RBAC)** — SALESMAN, ADMIN, PRODUCTION, AUDITOR (read-only), OWNER
5. **DB-LEVEL IMMUTABILITY** — PostgreSQL triggers on `stock_ledger` and `audit_logs`

## License

Private — NIT Trichy CDI Evaluation
