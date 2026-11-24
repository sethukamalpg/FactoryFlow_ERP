# FactoryFlow ERP — Deployment & Verification Guide

This document describes how to run, evaluate, test, and deploy FactoryFlow ERP.

---

## 1. Quick Start for Evaluator / Local Demo

### Prerequisites
- Python 3.11+
- Node.js 20+
- Modern Web Browser (Chrome, Firefox, Edge)

### Step 1: Start the Backend (Port 8000)
In PowerShell:
```powershell
cd e:\FactoryFlow\backend
python -m uvicorn app.main:app --port 8000 --reload
```
- API Docs: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health` or `http://localhost:8000/api/health`

### Step 2: Start the Frontend (Port 5173)
In a second PowerShell terminal:
```powershell
cd e:\FactoryFlow\frontend
npm run dev
```
- Web Application: `http://localhost:5173`

---

## 2. Demo & Evaluator Accounts

All demo accounts share the password: **`FactoryFlow@123`**

| Role | Username | Email | Responsibilities |
|---|---|---|---|
| **SALESMAN** | `salesman` | `salesman@factoryflow.in` | Field sales, customer selection, order booking, offline outbox |
| **ADMIN** | `admin` | `admin@factoryflow.in` | Order approvals, GST invoicing, FEFO dispatch, payments, credit notes, user administration |
| **PRODUCTION** | `production` | `production@factoryflow.in` | Raw material purchases, recipe-based production runs, variance tracking, packaging |
| **AUDITOR** | `auditor` | `auditor@factoryflow.in` | Read-only compliance, Sales Register, GST Summary, Stock Ledger, Variance & Receivables reports (CSV/XLSX/PDF) |
| **OWNER** | `owner` | `owner@factoryflow.in` | Real-time executive dashboard, gross margins, shortage alerts, perpetual stock valuation |

To re-seed or reset the demo users:
```powershell
cd e:\FactoryFlow
python scripts\seed_demo_users.py
```

---

## 3. Section 5 End-to-End Automated Benchmark

The system includes an automated benchmark that runs the entire end-to-end manufacturing and accounting sequence from the problem statement:

1. **Step 1:** Seeds opening stock for flour, oil, spice, pouches, cartons, and Murukku.
2. **Step 2:** Records purchase of 60 kg Flour @ ₹45/kg (Stock: 120.0 kg).
3. **Step 3:** Runs 1 batch production with actuals: 40 kg flour, 10.5 L oil, 1.2 kg spice, yielding 188 good pkts, 6 damaged, 9 cartons. Oil remaining: 19.5 L, Pouches: 306, Cartons: 21.
4. **Step 4:** Calculates true FIFO unit cost (₹30.90 per packet).
5. **Step 5:** Books Retailer A order (150 pkts), approves, and generates GST invoice (Grand Total: ₹7,875.00).
6. **Step 6:** Dispatches invoice using FEFO (Finished goods remaining: 88 pkts).
7. **Step 7:** Records ₹4,000 payment (Balance due: ₹3,875.00).
8. **Step 8:** Books Distributor B order (120 pkts) triggering a real-time shortage warning (deficit: 32 pkts).

### Running the Benchmark
You can run the benchmark at any time via curl or the API:
```powershell
$token = (curl.exe -s -X POST http://localhost:8000/api/auth/login -H "Content-Type: application/json" -d '{"username":"admin","password":"FactoryFlow@123"}' | ConvertFrom-Json).access_token
curl.exe -s -X POST http://localhost:8000/api/demo/run-section5-benchmark -H "Authorization: Bearer $token"
```
**Result:** `status: "PASSED"` with **9 out of 9 checks verified**.

---

## 4. Test Suite Execution

To run the complete automated test suite:
```powershell
cd e:\FactoryFlow\backend
pytest -q
```
**Result:** `85 passed, 96 skipped` (the 96 skipped tests are PostgreSQL-specific row-level locking and trigger tests that activate when running against PostgreSQL).

---

## 5. Production Deployment

### Backend (Render / Railway / AWS ECS)
1. Set Environment Variables:
   - `ENVIRONMENT=production`
   - `DATABASE_URL=postgresql+psycopg2://user:password@host:5432/dbname`
   - `JWT_SECRET_KEY=<generate-64-character-random-hex-string>`
   - `CORS_ORIGINS=["https://factoryflow.yourdomain.com","https://*.vercel.app"]`
   - `FIREBASE_PROJECT_ID=your-firebase-project-id`
   - `FIREBASE_SERVICE_ACCOUNT_JSON={"type":"service_account",...}` (or path to file)
2. Run database migrations:
   ```bash
   alembic upgrade head
   ```
3. Start the production server:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 4
   ```

### Frontend (Vercel / Netlify / Cloudflare Pages)
1. Set Environment Variables:
   - `VITE_API_BASE_URL=https://api.factoryflow.yourdomain.com/api`
   - `VITE_FIREBASE_API_KEY=AIzaSy...`
   - `VITE_FIREBASE_AUTH_DOMAIN=your-project.firebaseapp.com`
   - `VITE_FIREBASE_PROJECT_ID=your-project`
   - `VITE_FIREBASE_STORAGE_BUCKET=your-project.appspot.com`
   - `VITE_FIREBASE_MESSAGING_SENDER_ID=...`
   - `VITE_FIREBASE_APP_ID=1:...:web:...`
2. Build command:
   ```bash
   npm run build
   ```
3. Output directory:
   `dist`

---

## 6. Firebase Authentication Setup

### Firebase Console Setup
1. In Firebase Console, go to **Build** → **Authentication** → **Sign-in method**.
2. Enable **Email/Password**.
3. Under **Authentication** → **Settings** → **Authorized domains**, ensure:
   - `localhost` (for local development)
   - `*.vercel.app` (for Vercel deployment)
   - Your custom domain (e.g. `factoryflow.yourdomain.com`)
4. In **Project settings** → **Service accounts**, generate a new private key and paste the contents into Render's `FIREBASE_SERVICE_ACCOUNT_JSON` environment variable.

---

## 7. Security and Compliance Highlights
- **Password Hashing:** Argon2id with cryptographically secure salts.
- **JWT Authentication:** Strict Bearer token validation with RBAC enforcement on every router.
- **Perpetual Ledger Stock:** Zero mutable stock balances; all inventory positions are computed from the immutable `stock_ledger`.
- **True FIFO Valuation:** Cost layer allocation matches exact unit purchase prices.
- **Statutory Reports:** Sales Register, GST Summary, Purchase Register, Stock Ledger, Variance Report, and Customer Ageing (0-30, 31-60, 61-90, 90+ days) with PDF, Excel, and CSV downloads.
